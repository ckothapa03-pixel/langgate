import asyncio
import time
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from conftest import in_first_organization
from app import auth, mfa, sla
from app.db import HITLRequest
from app.main import create_app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("REQUIRE_MFA", raising=False)
    auth._attempts.clear()
    with TestClient(create_app(str(tmp_path))) as c:
        yield c
    auth._attempts.clear()


def sign_in(client, username, password="langgate-dev", code=""):
    return client.post("/api/v1/auth/login",
                       json={"username": username, "password": password, "code": code})


def headers(client, username, code=""):
    response = sign_in(client, username, code=code)
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def create(client, order="CSO-1", amount=400):
    body = {"order_id": order, "proposed_amount": amount}
    r = client.post("/api/v1/workflows/warranty_refund_v1/runs", json=body,
                    headers=headers(client, "operator"))
    assert r.status_code == 201, r.text
    return r.json()["request_id"]


def age(client, request_id, seconds):
    then = (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat()

    @in_first_organization
    async def change():
        async with client.app.state.sessions() as db:
            await db.execute(update(HITLRequest).where(HITLRequest.id == request_id)
                             .values(created_at=then))
            await db.commit()
    client.portal.call(change)


def test_a_request_is_escalated_once_after_half_its_time(client):
    fresh, waiting = create(client, "CSO-1"), create(client, "CSO-2")
    age(client, waiting, sla.seconds_for("MEDIUM") * 0.6)
    approver = headers(client, "approver")
    version = client.get(f"/api/v1/requests/{waiting}", headers=approver).json()["version"]
    client.portal.call(sla.sweep, client.app.state)
    client.portal.call(sla.sweep, client.app.state)

    row = client.get(f"/api/v1/requests/{waiting}", headers=approver).json()
    assert row["escalated_at"] and row["status"] == "PENDING" and row["version"] == version
    assert client.get(f"/api/v1/requests/{fresh}", headers=approver).json()["escalated_at"] is None
    logs = client.get("/api/v1/audit-logs", headers=headers(client, "admin")).json()
    assert sum(e["event_type"] == "ESCALATED" for e in logs) == 1


def test_report_counts_decisions_and_value(client):
    first, second = create(client, "CSO-1", 400), create(client, "CSO-2", 100.10)
    third = create(client, "CSO-3", 50)
    create(client, "CSO-4", 70)
    approver = headers(client, "approver")
    for request_id, action in ((first, "APPROVE"), (second, "APPROVE"), (third, "REJECT")):
        version = client.get(f"/api/v1/requests/{request_id}", headers=approver).json()["version"]
        r = client.post(f"/api/v1/requests/{request_id}/decide",
                        json={"action": action, "version": version, "reason": "checked"},
                        headers={**approver, "Idempotency-Key": request_id})
        assert r.status_code == 200, r.text
    report = client.get("/api/v1/reports?days=7", headers=approver).json()
    assert (report["created"], report["waiting_now"]) == (4, 1)
    assert report["approved_refunds"] == "500.10"
    assert report["rejected_percent"] == 33.3
    assert report["reviewers"][0]["username"] == "approver"
    assert report["reviewers"][0]["decisions"] == 3
    assert client.get("/api/v1/reports", headers=headers(client, "operator")).status_code == 403


def test_authenticator_codes_match_the_published_values():
    # RFC 6238, SHA-1: the secret "12345678901234567890" at 59 and 1111111109 seconds.
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    assert mfa.code_at(secret, 59 // 30) == "287082"
    assert mfa.code_at(secret, 1111111109 // 30) == "081804"
    assert mfa.matching_step(secret, "287082", now=59) == 1
    assert mfa.matching_step(secret, "287082", now=600) is None


def turn_on(client, username):
    head = headers(client, username)
    setup = client.post("/api/v1/users/me/mfa/setup", json={"password": "langgate-dev"}, headers=head)
    assert setup.status_code == 200, setup.text
    secret = setup.json()["secret"]
    code = mfa.code_at(secret, int(time.time() // 30) - 1)
    enabled = client.post("/api/v1/users/me/mfa/enable", json={"code": code}, headers=head)
    assert enabled.status_code == 200, enabled.text
    return secret, code, enabled.json()["recovery_codes"], head


def test_two_step_login(client):
    secret, used, recovery, old_session = turn_on(client, "approver")
    assert client.get("/api/v1/requests", headers=old_session).status_code == 401
    assert "authenticator" in sign_in(client, "approver").json()["detail"]
    assert sign_in(client, "approver", code="000000x").status_code == 401
    assert sign_in(client, "approver", code=used).status_code == 401  # used during set-up
    now = mfa.code_at(secret, int(time.time() // 30))
    assert sign_in(client, "approver", code=now).status_code == 200
    assert sign_in(client, "approver", code=now).status_code == 401  # never twice
    assert sign_in(client, "approver", code=recovery[0]).status_code == 200
    assert sign_in(client, "approver", code=recovery[0]).status_code == 401
    # A wrong password never reveals that two-step login is on.
    assert sign_in(client, "approver", "wrong").json()["detail"] == "Wrong username or password"


def test_guessing_codes_is_limited(client):
    turn_on(client, "approver")
    codes = [sign_in(client, "approver", code="abc").status_code for _ in range(7)]
    assert codes[-1] == 429


def test_admin_can_reset_a_lost_phone(client):
    turn_on(client, "approver")
    admin = headers(client, "admin")
    r = client.patch("/api/v1/users/approver", json={"reset_mfa": True}, headers=admin)
    assert r.status_code == 200 and r.json()["mfa"] is False
    assert sign_in(client, "approver").status_code == 200


def test_required_two_step_login_blocks_approvers_until_set_up(client, monkeypatch):
    monkeypatch.setenv("REQUIRE_MFA", "true")
    signed = sign_in(client, "approver").json()
    assert signed["user"]["mfa_needed"] is True
    head = {"Authorization": f"Bearer {signed['access_token']}"}
    assert client.get("/api/v1/requests", headers=head).status_code == 403
    assert client.get("/api/v1/requests", headers=headers(client, "operator")).status_code == 200
    turn_on(client, "approver")


def test_using_the_right_password_never_locks_you_out(client):
    for _ in range(4):
        head = turn_on(client, "approver")[3]
        admin = headers(client, "admin")
        client.patch("/api/v1/users/approver", json={"reset_mfa": True}, headers=admin)
    assert head
