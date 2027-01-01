import json

import pytest

from app import llm
from app.redact import redact
from test_api import APPROVER, client  # noqa: F401  (client is a fixture)


@pytest.mark.parametrize("secret", [
    "9876543210", "+91 98765 43210", "09876543210", "ravi.k@example.com",
    "1234 5678 9012", "4111-1111-1111-1111", "ABCDE1234F"])
def test_personal_details_are_removed(secret):
    cleaned = redact(f"Call me: {secret}. Order CSO-1001.")
    assert secret not in cleaned and "removed]" in cleaned and "CSO-1001" in cleaned


@pytest.mark.parametrize("text", [
    "Order CSO-9876543210: refund Rs 800.", "Refund 50000 rupees for CSO-48213 within 10 days."])
def test_order_numbers_and_amounts_are_kept(text):
    assert redact(text) == text


def test_the_model_and_the_database_never_see_them(client, monkeypatch):  # noqa: F811
    seen = []

    async def call_model(complaint):
        seen.append(complaint)
        return json.dumps({"action": "refund", "order_id": "CSO-7", "refund_amount": 100, "reason": "x"})

    monkeypatch.setattr(llm, "call_model", call_model)
    r = client.post("/api/v1/workflows/warranty_refund_v1/from-complaint", headers=APPROVER,
                    json={"complaint": "Order CSO-7 refund Rs 100, my phone is 9876543210."})
    assert r.status_code == 201, r.text
    row = client.get(f"/api/v1/requests/{r.json()['request_id']}", headers=APPROVER)
    history = client.get(f"/api/v1/threads/{r.json()['thread_id']}/history", headers=APPROVER)
    assert "9876543210" not in seen[0] + row.text + history.text
