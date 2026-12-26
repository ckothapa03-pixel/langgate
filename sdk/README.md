# langgate-sdk

Pause a LangGraph node until a person approves, edits or rejects the action.

```python
from langgate_sdk import hitl_gate

decision = hitl_gate(
    workflow_name="warranty_refund_v1",
    node_name="approval_gate_node",
    tool_name="issue_refund",
    args_model=args,          # a Pydantic model with the proposed values
    summary="Issue INR 400 refund",
    risk_level="HIGH",
)
if decision.action != "REJECT":
    ...                       # act on decision.final_args
```

LangGraph re-runs the whole node on resume, so put nothing with side effects before this call.
