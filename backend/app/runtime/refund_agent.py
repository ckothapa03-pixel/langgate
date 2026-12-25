from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from opentelemetry import trace
from pydantic import BaseModel, ConfigDict, Field

from langgate_sdk import hitl_gate

tracer = trace.get_tracer("langgate.agent")


class RefundArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: str = Field(..., description="CSO / Order Reference Number")
    refund_amount: float = Field(..., gt=0, le=50000)
    currency: str = Field(default="INR")
    notify_customer: bool = Field(default=True)


class AgentState(TypedDict, total=False):
    order_id: str
    proposed_amount: float
    complaint: str  # only set when an LLM made the proposal
    ai_reason: str
    status: str
    result_message: str


def propose_refund(state: AgentState) -> AgentState:
    return {"status": "AWAITING_APPROVAL"}


def approval_gate_node(state: AgentState) -> AgentState:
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
        # A real payment/ERP call goes here (pass it an idempotency key).
        return {
            "status": "COMPLETED",
            "result_message": f"Refunded {final.currency} {final.refund_amount:.2f}",
        }


def build_refund_graph(checkpointer):
    g = StateGraph(AgentState)
    g.add_node("propose_refund", propose_refund)
    g.add_node("approval_gate_node", approval_gate_node)
    g.add_edge(START, "propose_refund")
    g.add_edge("propose_refund", "approval_gate_node")
    g.add_edge("approval_gate_node", END)
    return g.compile(checkpointer=checkpointer)
