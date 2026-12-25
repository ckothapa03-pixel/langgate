from typing import Literal, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from opentelemetry import trace
from pydantic import BaseModel, ConfigDict, Field

from langgate_sdk import hitl_gate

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


class AgentState(TypedDict, total=False):
    order_id: str
    proposed_amount: float
    complaint: str  # only set when an LLM made the proposal
    ai_reason: str
    part_name: str  # set for a replacement instead of a refund
    quantity: int
    status: str
    result_message: str


def action_key(config: RunnableConfig, tool: str) -> str:
    # One per case, so re-running the step can never count as a new action.
    return f"{config['configurable']['thread_id']}:{tool}"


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
                          **{k: state[k] for k in ("complaint", "ai_reason") if state.get(k)}},
    )
    if decision.action == "REJECT":
        return {"status": "REJECTED", "result_message": decision.reason}

    final = RefundArgs.model_validate(decision.final_args or args.model_dump())
    with tracer.start_as_current_span("tool.issue_refund"):
        reference = actions.execute("issue_refund", final.model_dump(mode="json"),
                                    action_key(config, "issue_refund"))
        return {
            "status": "COMPLETED",
            "result_message": f"Refunded {final.currency} {final.refund_amount:.2f}"
                              + (f" (ref {reference})" if reference else ""),
        }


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
                          **{k: state[k] for k in ("complaint", "ai_reason") if state.get(k)}},
    )
    if decision.action == "REJECT":
        return {"status": "REJECTED", "result_message": decision.reason}

    final = ReplacementArgs.model_validate(decision.final_args or args.model_dump())
    with tracer.start_as_current_span("tool.send_replacement"):
        reference = actions.execute("send_replacement", final.model_dump(mode="json"),
                                    action_key(config, "send_replacement"))
        return {"status": "COMPLETED",
                "result_message": f"Replacement sent: {final.quantity} x {final.part_name}"
                                  + (f" (ref {reference})" if reference else "")}


def which_gate(state: AgentState) -> str:
    return "replacement_gate_node" if state.get("part_name") else "approval_gate_node"


def build_refund_graph(checkpointer):
    g = StateGraph(AgentState)
    g.add_node("propose_refund", propose_refund)
    g.add_node("approval_gate_node", approval_gate_node)
    g.add_edge(START, "propose_refund")
    g.add_node("replacement_gate_node", replacement_gate_node)
    g.add_conditional_edges("propose_refund", which_gate,
                            ["approval_gate_node", "replacement_gate_node"])
    g.add_edge("approval_gate_node", END)
    g.add_edge("replacement_gate_node", END)
    return g.compile(checkpointer=checkpointer)
