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

## Agents that run somewhere else

An admin creates a key under **Agents**. Then:

```python
from langgate_sdk import LangGateClient

gate = LangGateClient("http://localhost:8000", key)   # keep the key in an environment variable
gate.submit("ticket-881", "send_coupon", "Give a 200 INR coupon",
            {"customer_id": "C-42", "amount": 200}, editable_fields=["amount"])
result = gate.wait("ticket-881")
if result["may_execute"]:  # false if rejected, stopped, or already reported
    reference = send_coupon(**result["args"])         # your own code
    gate.done("ticket-881", True, reference)
```
