import asyncio
import sqlite3
import uuid

import httpx
import pytest

from app import actions
from conftest import sqlite_only
from fastapi.testclient import TestClient

from app.auth import make_token
from app.main import create_app

def bearer(user):
    return {"Authorization": f"Bearer {make_token(user, 'access', 600)}"}


APPROVER = bearer("approver")
ADMIN = bearer("admin")


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(str(tmp_path))) as c:
        yield c


def start(client, amount=400):
    r = client.post("/api/v1/workflows/warranty_refund_v1/runs", headers=APPROVER,
                    json={"order_id": "CSO-98421", "proposed_amount": amount})
    assert r.status_code == 201, r.text
    return r.json()["request_id"]


def decide(client, rid, action, key=None, headers=APPROVER, **body):
    return client.post(f"/api/v1/requests/{rid}/decide",
                       headers={**headers, "Idempotency-Key": key or str(uuid.uuid4())},
                       json={"action": action, "version": 1, **body})


def args(amount, order="CSO-98421"):
    return {"order_id": order, "refund_amount": amount, "currency": "INR", "notify_customer": True}


def test_edit_reaches_tool(client):
    rid = start(client)
    r = decide(client, rid, "EDIT_AND_APPROVE", modified_args=args(250), reason="partial warranty")
    assert r.status_code == 200, r.text
    assert r.json()["result_message"] == "Refunded INR 250.00 (simulated, nothing was sent)"
    assert client.get("/api/v1/audit-logs/verify", headers=ADMIN).json() == {"valid": True, "records": 3}


def test_approve_and_reject(client):
    assert decide(client, start(client), "APPROVE").json()["graph_execution_status"] == "COMPLETED"
    r = decide(client, start(client), "REJECT", reason="out of warranty")
    assert r.json()["graph_execution_status"] == "REJECTED"


@pytest.mark.parametrize("body,code", [
    (dict(modified_args=args(481), reason="x"), 400),                 # more than 20% up
    (dict(modified_args=args(250, "CSO-1"), reason="x"), 400),        # read-only field
    (dict(modified_args=args(-5), reason="x"), 400),                  # schema
    (dict(modified_args={**args(250), "hack": 1}, reason="x"), 400),  # extra key
    (dict(modified_args=args(250), reason="  "), 422),                # no reason
])
def test_bad_edit_keeps_item_pending(client, body, code):
    rid = start(client)
    assert decide(client, rid, "EDIT_AND_APPROVE", **body).status_code == code
    assert client.get(f"/api/v1/requests/{rid}", headers=APPROVER).json()["status"] == "PENDING"


def test_approve_cannot_smuggle_args(client):
    assert decide(client, start(client), "APPROVE", modified_args=args(50000)).status_code == 422


def test_roles_and_retry(client):
    rid = start(client)
    assert decide(client, rid, "APPROVE", headers=bearer("operator")).status_code == 403
    assert decide(client, rid, "APPROVE", key="k1").status_code == 200
    assert decide(client, rid, "APPROVE", key="k1").json()["replayed"] is True
    assert decide(client, rid, "APPROVE", key="k2").status_code == 409


def test_twenty_concurrent_decisions_run_tool_once(tmp_path):
    async def run():
        app = create_app(str(tmp_path))
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
                rid = (await c.post("/api/v1/workflows/warranty_refund_v1/runs", headers=APPROVER,
                                    json={"order_id": "A", "proposed_amount": 400})).json()["request_id"]
                responses = await asyncio.gather(*[
                    c.post(f"/api/v1/requests/{rid}/decide",
                           headers={**APPROVER, "Idempotency-Key": str(i)},
                           json={"action": "APPROVE", "version": 1})
                    for i in range(20)])
                logs = (await c.get("/api/v1/audit-logs", headers=ADMIN)).json()
        assert sorted(r.status_code for r in responses) == [200] + [409] * 19
        assert [x["event_type"] for x in logs] == ["CREATED", "APPROVED", "RESUMED"]
    asyncio.run(run())


@sqlite_only
def test_tampering_is_detected(client, tmp_path):
    decide(client, start(client), "APPROVE")
    with sqlite3.connect(tmp_path / "langgate.db") as db:
        db.execute("UPDATE audit_logs SET actor_id='mallory' WHERE seq_id=2")
    assert client.get("/api/v1/audit-logs/verify", headers=ADMIN).json() == {"valid": False, "broken_at_seq_id": 2}


def test_login_refresh_logout(client):
    url = "/api/v1/auth"
    assert client.post(f"{url}/login", json={"username": "approver", "password": "no"}).status_code == 401
    r = client.post(f"{url}/login", json={"username": "approver", "password": "langgate-dev"})
    assert r.json()["user"]["role"] == "APPROVER"
    assert "HttpOnly" in r.headers["set-cookie"]
    token = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert client.get("/api/v1/requests", headers=token).status_code == 200
    assert client.post(f"{url}/refresh").status_code == 200
    client.post(f"{url}/logout")
    assert client.post(f"{url}/refresh").status_code == 401


def test_bad_tokens_and_old_headers_are_refused(client):
    for headers in ({}, {"X-User": "a", "X-Role": "ADMIN"}, {"Authorization": "Bearer junk"},
                    {"Authorization": f"Bearer {make_token('admin', 'refresh', 600)}"},
                    {"Authorization": f"Bearer {make_token('admin', 'access', -1)}"}):
        assert client.get("/api/v1/requests", headers=headers).status_code == 401
    assert client.get("/api/v1/audit-logs", headers=APPROVER).status_code == 403


def test_stream_needs_login(client):
    assert client.get("/api/v1/events/stream").status_code == 401


def test_graph_shows_where_the_run_is(client):
    def states(rid):
        body = client.get(f"/api/v1/requests/{rid}/graph", headers=APPROVER).json()
        return [n["state"] for n in body["nodes"]]

    rid = start(client)
    assert states(rid) == ["done", "done", "paused", "pending"]
    decide(client, rid, "APPROVE")
    assert states(rid) == ["done", "done", "done", "paused"]  # no ACTION_URL: the last step was only simulated
    rid = start(client)
    decide(client, rid, "REJECT", reason="no")
    assert states(rid) == ["done", "done", "rejected", "rejected"]


def test_cap_applies_to_plain_approval_but_reject_still_works(client):
    rid = start(client, 20000)
    assert decide(client, rid, "APPROVE").status_code == 400
    assert decide(client, rid, "REJECT", reason="over the cap").status_code == 200


def test_csv_export_is_safe_for_excel_and_restricted(client):
    decide(client, start(client), "REJECT", reason="=1+1")
    r = client.get("/api/v1/audit-logs?format=csv", headers=ADMIN)
    assert r.headers["content-type"].startswith("text/csv")
    assert r.text.splitlines()[0].startswith("seq_id,request_id")
    assert "'=1+1" in r.text
    assert client.get("/api/v1/audit-logs?format=csv", headers=APPROVER).status_code == 403


def test_the_report_counts_actions_that_ran_apart_from_approvals(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(actions, "execute", lambda *args, **kwargs: "TXN-1")  # a service that accepts it
    request_id = start(client)
    before = client.get("/api/v1/reports?days=1", headers=ADMIN).json()
    assert before["executed"] == 0
    assert decide(client, request_id, "APPROVE").status_code == 200
    assert client.get("/api/v1/reports?days=1", headers=ADMIN).json()["executed"] == 1
