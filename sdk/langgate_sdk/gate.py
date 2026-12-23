from typing import Any, Literal

from langgraph.types import interrupt
from pydantic import BaseModel, Field

RiskLevel = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]


class HITLInterruptPayload(BaseModel):
    gate_version: str = "1.0"
    workflow_name: str
    node_name: str
    tool_name: str
    risk_level: RiskLevel
    summary: str
    proposed_args: dict[str, Any]
    args_json_schema: dict[str, Any]
    editable_fields: list[str] = Field(default_factory=list)
    context_snapshot: dict[str, Any] = Field(default_factory=dict)


class HITLDecision(BaseModel):
    action: Literal["APPROVE", "EDIT_AND_APPROVE", "REJECT"]
    final_args: dict[str, Any] | None = None
    reviewer_id: str
    reason: str = ""
    decided_at: str


def hitl_gate(
    *,
    workflow_name: str,
    node_name: str,
    tool_name: str,
    args_model: BaseModel,
    summary: str,
    risk_level: RiskLevel = "HIGH",
    editable_fields: list[str] | None = None,
    context_snapshot: dict[str, Any] | None = None,
) -> HITLDecision:
    """Pause the graph until a human decides.

    LangGraph re-runs the whole node on resume, so never put side effects
    in the node before this call.
    """
    if editable_fields is None:  # an empty list means "nothing is editable"
        editable_fields = list(type(args_model).model_fields)

    payload = HITLInterruptPayload(
        workflow_name=workflow_name,
        node_name=node_name,
        tool_name=tool_name,
        risk_level=risk_level,
        summary=summary,
        proposed_args=args_model.model_dump(mode="json"),
        args_json_schema=type(args_model).model_json_schema(),
        editable_fields=editable_fields,
        context_snapshot=context_snapshot or {},
    )
    return HITLDecision.model_validate(interrupt(payload.model_dump(mode="json")))
