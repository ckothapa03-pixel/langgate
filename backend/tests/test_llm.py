import json

import pytest

from app import llm
from test_api import ADMIN, APPROVER, client, decide  # noqa: F401  (client is a fixture)

URL = "/api/v1/workflows/warranty_refund_v1/from-complaint"
TEXT = "Order CSO-555: battery failed, please refund Rs 800."


def fake(answer):
    async def call_model(complaint):
        return answer if isinstance(answer, str) else json.dumps(answer)
    return call_model


def test_complaint_becomes_a_pending_request(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(llm, "call_model", fake(
        {"action": "refund", "order_id": "CSO-555", "refund_amount": 800, "reason": "Battery failed."}))
    r = client.post(URL, headers=APPROVER, json={"complaint": TEXT})
    assert r.status_code == 201, r.text
    row = client.get(f"/api/v1/requests/{r.json()['request_id']}", headers=APPROVER).json()
    assert row["status"] == "PENDING" and row["risk_level"] == "HIGH"
    assert row["context_snapshot"]["complaint"] == TEXT
    assert decide(client, row["id"], "APPROVE").json()["result_message"] == "Refunded INR 800.00 (simulated, nothing was sent)"


def test_complaint_can_become_a_replacement(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(llm, "call_model", fake(
        {"action": "replacement", "order_id": "CSO-555", "part_name": "battery",
         "quantity": None, "refund_amount": None, "reason": "Battery failed."}))
    text = "Order CSO-555: please send a new battery."
    r = client.post(URL, headers=APPROVER, json={"complaint": text})
    assert r.status_code == 201, r.text
    row = client.get(f"/api/v1/requests/{r.json()['request_id']}", headers=APPROVER).json()
    assert row["tool_name"] == "send_replacement" and row["proposed_args"]["quantity"] == 1
    assert row["context_snapshot"]["complaint"] == text


@pytest.mark.parametrize("answer", [
    {"action": "replacement", "order_id": "CSO-555", "part_name": "mouse", "reason": "x"},
    "[]",
    "not json",
    {"action": "refund", "order_id": None, "refund_amount": 800, "reason": "x"},
    {"action": "refund", "order_id": "CSO-999", "refund_amount": 800, "reason": "made-up order"},
    {"action": "refund", "order_id": "CSO-555", "refund_amount": 999999, "reason": "too large"},
])
def test_bad_model_output_creates_nothing(client, monkeypatch, answer):  # noqa: F811
    monkeypatch.setattr(llm, "call_model", fake(answer))
    assert client.post(URL, headers=APPROVER, json={"complaint": TEXT}).status_code == 422
    assert client.get("/api/v1/requests", headers=ADMIN).json() == []


def test_without_a_key_the_feature_says_so(client, monkeypatch):  # noqa: F811
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    assert client.post(URL, headers=APPROVER, json={"complaint": TEXT}).status_code == 503
