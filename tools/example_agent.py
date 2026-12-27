"""Sends one action for approval, waits, and reports back. Nothing real is sent.

PowerShell:  $env:LANGGATE_AGENT_KEY = "lg_..."   then   python tools/example_agent.py
"""
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "sdk"))
from langgate_sdk.client import LangGateClient  # noqa: E402

gate = LangGateClient(os.getenv("LANGGATE_URL", "http://localhost:8000"),
                      os.environ["LANGGATE_AGENT_KEY"])
job = f"example-{int(time.time())}"
gate.submit(job, "send_coupon", "Give a 200 INR coupon",
            {"customer_id": "C-42", "amount": 200}, editable_fields=["amount"],
            reason="The delivery was late")
print("Waiting for someone to decide in LangGate...")
result = gate.wait(job)
print("Decision:", result["status"], result["args"] or result["reason"])
if result["status"] in ("APPROVED", "EDITED"):
    gate.done(job, True, "TEST-COUPON")
    print("Reported back. No real coupon was sent.")
