from datetime import date
from decimal import Decimal
from typing import Literal, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from opentelemetry import trace
from pydantic import BaseModel, ConfigDict, Field

from langgate_sdk import HITLDecision, HITLInterruptPayload, hitl_gate

from .. import actions

tracer = trace.get_tracer("langgate.agent")


class RefundArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: str = Field(..., description="CSO / Order Reference Number")
    refund_amount: float = Field(..., gt=0, le=50000)
    currency: str = Field(default="INR")
    notify_customer: bool = Field(default=True)


class ReplacementArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: str = Field(..., description="CSO / Order Reference Number")
    part_name: Literal["battery", "charger", "keyboard", "screen"]
    quantity: int = Field(default=1, ge=1, le=5)
    express_shipping: bool = Field(default=False)


class Contact(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=80)
    email: str = Field(..., max_length=120, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class VisitArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: str = Field(..., description="CSO / Order Reference Number")
    visit_date: date
    contact: Contact
    parts: list[str] = Field(default_factory=list, max_length=5)
    onsite: bool = True


class AgentState(TypedDict, total=False):
    order_id: str
    proposed_amount: float
    complaint: str  # only set when an LLM made the proposal
    ai_reason: str
    part_name: str  # set for a replacement instead of a refund
    quantity: int
    visit: dict  # set for a service visit
    order: dict  # what the order service said, when it is connected
    external: dict  # an action sent by another agent
    status: str
    result_message: str
    outcome_source: str  # "service" or "simulated"


def action_key(config: RunnableConfig, tool: str) -> str:
    # One per case, so re-running the step can never count as a new action.
    return f"{config['configurable']['thread_id']}:{tool}"


def outcome(reference: str, message: str) -> AgentState:
    """Without a reference no service was called (ACTION_URL is not set), so say so."""
    if not reference:
        return {"status": "COMPLETED", "outcome_source": "simulated",
                "result_message": f"{message} (simulated, nothing was sent)"}
    return {"status": "COMPLETED", "outcome_source": "service",
            "result_message": f"{message} (ref {reference})"}


def propose_refund(state: AgentState) -> AgentState:
    return {"status": "AWAITING_APPROVAL"}


def approval_gate_node(state: AgentState, config: RunnableConfig) -> AgentState:
    args = RefundArgs(order_id=state["order_id"], refund_amount=state["proposed_amount"])
    decision = hitl_gate(
        workflow_name="warranty_refund_v1",
        node_name="approval_gate_node",
        tool_name="issue_refund",
        args_model=args,
        risk_level="HIGH" if args.refund_amount > 500 else "MEDIUM",
        summary=f"Issue {args.currency} {args.refund_amount:.2f} refund for {args.order_id}",
        editable_fields=["refund_amount", "notify_customer"],
        context_snapshot={"order_id": args.order_id,
                          **{k: state[k] for k in ("complaint", "ai_reason", "order") if state.get(k)}},
    )
    if decision.action == "REJECT":
        return {"status": "REJECTED", "result_message": decision.reason}

    final = RefundArgs.model_validate(decision.final_args or args.model_dump())
    with tracer.start_as_current_span("tool.issue_refund"):
        # Paise as a whole number too, so the payment service never has to round.
        payload = {**final.model_dump(mode="json"),
                   "refund_amount_minor": int(Decimal(str(final.refund_amount)) * 100)}
        reference = actions.execute("issue_refund", payload,
                                    action_key(config, "issue_refund"))
        return outcome(reference, f"Refunded {final.currency} {final.refund_amount:.2f}")


def replacement_gate_node(state: AgentState, config: RunnableConfig) -> AgentState:
    args = ReplacementArgs(order_id=state["order_id"], part_name=state["part_name"],
                           quantity=state["quantity"])
    decision = hitl_gate(
        workflow_name="warranty_replacement_v1",
        node_name="replacement_gate_node",
        tool_name="send_replacement",
        args_model=args,
        risk_level="HIGH" if args.part_name == "screen" else "MEDIUM",
        summary=f"Send {args.quantity} x {args.part_name} for {args.order_id}",
        editable_fields=["part_name", "quantity", "express_shipping"],
        context_snapshot={"order_id": args.order_id,
                          **{k: state[k] for k in ("complaint", "ai_reason", "order") if state.get(k)}},
    )
    if decision.action == "REJECT":
        return {"status": "REJECTED", "result_message": decision.reason}

    final = ReplacementArgs.model_validate(decision.final_args or args.model_dump())
    with tracer.start_as_current_span("tool.send_replacement"):
        reference = actions.execute("send_replacement", final.model_dump(mode="json"),
                                    action_key(config, "send_replacement"))
        return outcome(reference, f"Replacement sent: {final.quantity} x {final.part_name}")


def visit_gate_node(state: AgentState, config: RunnableConfig) -> AgentState:
    args = VisitArgs.model_validate(state["visit"])
    decision = hitl_gate(
        workflow_name="service_visit_v1",
        node_name="visit_gate_node",
        tool_name="schedule_visit",
        args_model=args,
        risk_level="MEDIUM",
        summary=f"Schedule a service visit on {args.visit_date} for {args.order_id}",
        editable_fields=["visit_date", "contact", "parts", "onsite"],
        context_snapshot={"order_id": args.order_id,
                          **({"order": state["order"]} if state.get("order") else {})},
    )
    if decision.action == "REJECT":
        return {"status": "REJECTED", "result_message": decision.reason}

    final = VisitArgs.model_validate(decision.final_args or args.model_dump(mode="json"))
    with tracer.start_as_current_span("tool.schedule_visit"):
        reference = actions.execute("schedule_visit", final.model_dump(mode="json"),
                                    action_key(config, "schedule_visit"))
        return outcome(reference, f"Visit booked for {final.visit_date}")


def external_gate_node(state: AgentState) -> AgentState:
    """For another agent's action: only record the decision. The agent carries it out."""
    sent = state["external"]
    payload = HITLInterruptPayload(
        workflow_name="external_action_v1", node_name="external_gate_node",
        tool_name=sent["tool_name"], risk_level=sent["risk_level"], summary=sent["summary"],
        proposed_args=sent["args"], args_json_schema=sent["schema"],
        editable_fields=sent["editable_fields"],
        context_snapshot={"agent": sent["agent"], "agent_reason": sent["reason"]})
    decision = HITLDecision.model_validate(interrupt(payload.model_dump(mode="json")))
    if decision.action == "REJECT":
        return {"status": "REJECTED", "result_message": decision.reason}
    return {"status": "COMPLETED",
            "result_message": f"Approved. {sent['agent']} can now carry it out."}


def which_gate(state: AgentState) -> str:
    if state.get("external"):
        return "external_gate_node"
    if state.get("visit"):
        return "visit_gate_node"
    return "replacement_gate_node" if state.get("part_name") else "approval_gate_node"


def build_refund_graph(checkpointer):
    g = StateGraph(AgentState)
    g.add_node("propose_refund", propose_refund)
    g.add_node("approval_gate_node", approval_gate_node)
    g.add_edge(START, "propose_refund")
    g.add_node("replacement_gate_node", replacement_gate_node)
    g.add_conditional_edges("propose_refund", which_gate,
                            ["approval_gate_node", "replacement_gate_node", "visit_gate_node",
                             "external_gate_node"])
    g.add_edge("approval_gate_node", END)
    g.add_edge("replacement_gate_node", END)
    g.add_node("visit_gate_node", visit_gate_node)
    g.add_edge("visit_gate_node", END)
    g.add_node("external_gate_node", external_gate_node)
    g.add_edge("external_gate_node", END)
    return g.compile(checkpointer=checkpointer)
