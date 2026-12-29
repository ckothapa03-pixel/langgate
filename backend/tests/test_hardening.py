import time

from sqlalchemy import select, update

from conftest import in_first_organization
from app import execution, mfa, secretbox
from app.db import Account, ExecutionJob, HITLRequest
from test_escalation_mfa import client, headers, turn_on  # noqa: F401  (client is a fixture)


def test_two_step_login_needs_a_code_to_turn_off(client):  # noqa: F811
    secret, _, recovery, _ = turn_on(client, "approver")
    head = headers(client, "approver", code=recovery[0])
    off = "/api/v1/users/me/mfa/disable"
    body = {"password": "langgate-dev"}
    assert client.post(off, json=body, headers=head).status_code == 422
    assert client.post(off, json={**body, "code": "nonsense"}, headers=head).status_code == 403
    now = mfa.code_at(secret, int(time.time() // 30))
    assert client.post(off, json={**body, "code": now}, headers=head).status_code == 200


def test_the_key_is_encrypted_when_mfa_key_is_set(client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("MFA_KEY", "k" * 40)
    secret, _, recovery, _ = turn_on(client, "approver")

    @in_first_organization
    async def stored():
        async with client.app.state.sessions() as db:
            return await db.scalar(select(Account.totp_secret).where(Account.username == "approver"))
    value = client.portal.call(stored)
    assert value.startswith("enc:") and secret not in value
    assert headers(client, "approver", code=mfa.code_at(secret, int(time.time() // 30)))
    monkeypatch.setenv("MFA_KEY", "other" * 10)
    assert secretbox.decrypt(value) is None
    assert headers(client, "approver", code=recovery[0])  # recovery codes still work


def test_only_refunds_of_our_own_are_counted(client):  # noqa: F811
    admin = headers(client, "admin")
    key = client.post("/api/v1/agents", headers=admin, json={"name": "billing"}).json()["key"]
    agent = {"Authorization": f"Bearer {key}"}
    r = client.post("/api/v1/agent/actions", headers=agent, json={
        "external_id": "a1", "tool_name": "credit", "summary": "Give credit",
        "args": {"refund_amount": "lots"}, "risk_level": "LOW"})
    assert r.status_code == 201, r.text
    request_id = r.json()["request_id"]
    row = client.get(f"/api/v1/requests/{request_id}", headers=admin).json()
    assert row["risk_level"] == "HIGH"  # the agent asked for LOW
    r = client.post(f"/api/v1/requests/{request_id}/decide", headers={**admin, "Idempotency-Key": "k1"},
                    json={"action": "APPROVE", "version": row["version"]})
    assert r.status_code == 200, r.text
    report = client.get("/api/v1/reports", headers=admin)
    assert report.status_code == 200 and report.json()["approved_refunds"] == "0.00"


def test_an_admin_can_lower_the_floor_for_one_agent(client):  # noqa: F811
    admin = headers(client, "admin")
    key = client.post("/api/v1/agents", headers=admin, json={"name": "notes"}).json()["key"]
    assert client.post("/api/v1/agents/notes/min-risk", headers=admin,
                       json={"min_risk": "LOW"}).status_code == 204
    r = client.post("/api/v1/agent/actions", headers={"Authorization": f"Bearer {key}"}, json={
        "external_id": "n1", "tool_name": "note", "summary": "Add a note",
        "args": {"text": "hi"}, "risk_level": "LOW"})
    row = client.get(f"/api/v1/requests/{r.json()['request_id']}", headers=admin).json()
    assert row["risk_level"] == "LOW"


def test_a_worker_that_lost_the_job_cannot_record_a_result(client):  # noqa: F811
    created = client.post("/api/v1/workflows/warranty_refund_v1/runs", headers=headers(client, "operator"),
                          json={"order_id": "CSO-7", "proposed_amount": 40}).json()
    request_id = created["request_id"]

    @in_first_organization
    async def scenario():
        sessions = client.app.state.sessions
        async with sessions() as db:
            await db.execute(update(HITLRequest).where(HITLRequest.id == request_id)
                             .values(status="RESUMING"))
            db.add(ExecutionJob(request_id=request_id, decision="APPROVE", final_args={},
                                reviewer="approver", reason=""))
            await db.commit()
        first = await execution.take(sessions, request_id)
        assert await execution.take(sessions, request_id) is None  # leased
        assert await execution.renew(sessions, first)
        async with sessions() as db:  # the lease runs out and another server takes over
            await db.execute(update(ExecutionJob).values(lease_until=0))
            await db.commit()
        second = await execution.take(sessions, request_id)
        assert not await execution.renew(sessions, first)
        async with sessions() as db:
            row = await db.get(HITLRequest, request_id)
        late = await execution.settle(client.app.state, row, first, "APPROVED",
                                      event="RESUMED", actor="approver")
        ok = await execution.settle(client.app.state, row, second, "UNKNOWN",
                                    event="UNKNOWN", actor="SYSTEM")
        return late, ok

    assert client.portal.call(scenario) == (False, True)
