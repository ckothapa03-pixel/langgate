import httpx
import pytest
from fastapi.testclient import TestClient

from app import orders
from app.main import create_app
from test_api import ADMIN, APPROVER, client, decide  # noqa: F401
from test_api import bearer

OPERATOR = bearer("operator")

PAID = {"amount_paid": 500, "currency": "INR", "warranty_until": "2099-01-01", "customer": "Asha"}


def fake_orders(monkeypatch, book):
    monkeypatch.setenv("ORDER_SERVICE_URL", "http://orders.test")

    def lookup(order_id):
        if book.get(order_id) == "down":
            raise orders.OrderServiceDown("The order service did not answer properly.")
        return book.get(order_id)
    monkeypatch.setattr(orders, "lookup", lookup)


def refund(client, order, amount):
    return client.post("/api/v1/workflows/warranty_refund_v1/runs", headers=OPERATOR,
                       json={"order_id": order, "proposed_amount": amount})


def test_only_real_orders_up_to_the_amount_paid_are_queued(client, monkeypatch):
    fake_orders(monkeypatch, {"CSO-1": dict(PAID), "CSO-9": "down"})
    assert refund(client, "CSO-404", 100).status_code == 400
    assert refund(client, "CSO-1", 501).status_code == 400
    assert refund(client, "CSO-9", 100).status_code == 503
    assert client.get("/api/v1/requests", headers=ADMIN).json() == []
    rid = refund(client, "CSO-1", 400).json()["request_id"]
    row = client.get(f"/api/v1/requests/{rid}", headers=APPROVER).json()
    assert row["context_snapshot"]["order"]["amount_paid"] == 500


def test_the_order_is_checked_again_when_approving(client, monkeypatch):
    book = {"CSO-1": dict(PAID)}
    fake_orders(monkeypatch, book)
    rid = refund(client, "CSO-1", 450).json()["request_id"]
    book["CSO-1"]["amount_paid"] = 300
    assert decide(client, rid, "APPROVE").status_code == 400
    assert decide(client, rid, "REJECT", reason="Price was corrected").status_code == 200


def test_lookup_reads_the_service_and_rejects_bad_numbers(monkeypatch):
    monkeypatch.setenv("ORDER_SERVICE_URL", "http://orders.test")
    seen = []

    def handler(request):
        seen.append((request.url.path, request.headers["X-LangGate-Signature"]))
        if request.url.path == "/orders/CSO-1":
            return httpx.Response(200, json={**PAID, "warranty_until": "2000-01-01", "extra": "x"})
        return httpx.Response(404 if request.url.path == "/orders/CSO-2" else 500)
    transport = httpx.MockTransport(handler)
    order = orders.lookup("CSO-1", transport)
    assert order["in_warranty"] is False and "extra" not in order
    assert orders.lookup("CSO-2", transport) is None
    assert orders.lookup("../admin", transport) is None and len(seen) == 2
    with pytest.raises(orders.OrderServiceDown):
        orders.lookup("CSO-3", transport)


def agent(client, name="billing"):
    key = client.post("/api/v1/agents", headers=ADMIN, json={"name": name}).json()["key"]
    return {"Authorization": f"Bearer {key}"}


def action(**changes):
    return {"external_id": "t-1", "tool_name": "send_coupon", "summary": "Give a coupon",
            "args": {"customer_id": "C-42", "amount": 200, "tags": ["late"]},
            "editable_fields": ["amount"], **changes}


def test_another_agent_can_ask_and_learn_the_decision(client):
    mine = agent(client)
    r = client.post("/api/v1/agent/actions", headers=mine, json=action())
    assert r.status_code == 201, r.text
    rid = r.json()["request_id"]
    again = client.post("/api/v1/agent/actions", headers=mine, json=action())
    assert again.status_code == 200 and again.json()["request_id"] == rid
    assert client.post("/api/v1/agent/actions", headers=mine,
                       json=action(args={"amount": 1})).status_code == 409
    url = "/api/v1/agent/actions/t-1"
    assert client.get(url, headers=mine).json()["args"] is None
    assert client.post(url + "/done", headers=mine, json={"succeeded": True}).status_code == 409
    assert client.get(f"/api/v1/requests/{rid}/graph", headers=APPROVER).status_code == 200

    changed = {"customer_id": "C-99", "amount": 150, "tags": ["late"]}
    assert decide(client, rid, "EDIT_AND_APPROVE", reason="x", modified_args=changed).status_code == 400
    r = decide(client, rid, "EDIT_AND_APPROVE", reason="Smaller coupon",
               modified_args={**changed, "customer_id": "C-42"})
    assert r.status_code == 200, r.text
    result = client.get(url, headers=mine).json()
    assert result["status"] == "EDITED" and result["args"]["amount"] == 150
    done = {"succeeded": True, "reference": "CPN-1"}
    assert client.post(url + "/done", headers=mine, json=done).status_code == 200
    assert client.post(url + "/done", headers=mine, json=done).json()["repeat"]  # safe
    assert client.post(url + "/done", headers=mine,
                       json={**done, "reference": "CPN-2"}).status_code == 409
    assert client.get("/api/v1/audit-logs/verify", headers=ADMIN).json()["valid"]


def test_agent_keys_give_no_other_access(client):
    mine, other = agent(client), agent(client, "shipping")
    client.post("/api/v1/agent/actions", headers=mine, json=action())
    assert client.get("/api/v1/agent/actions/t-1", headers=other).status_code == 404
    assert client.get("/api/v1/requests", headers=mine).status_code == 401
    assert client.get("/api/v1/agent/actions/t-1", headers=APPROVER).status_code == 401
    assert client.post("/api/v1/agents", headers=APPROVER, json={"name": "nope"}).status_code == 403
    for bad in ({"args": {}}, {"args": {"a": {"$ref": "http://x"}}}, {"editable_fields": ["x"]}):
        assert client.post("/api/v1/agent/actions", headers=mine,
                           json=action(external_id="t-2", **bad)).status_code == 422, bad
    assert client.post("/api/v1/agents/billing/disable", headers=ADMIN).status_code == 204
    assert client.get("/api/v1/agent/actions/t-1", headers=mine).status_code == 401
