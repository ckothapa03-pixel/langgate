import asyncio

from sqlalchemy import select, update

from conftest import in_first_organization
from app import auth, notify
from app.db import Notification
from test_api import ADMIN, APPROVER, args, client, decide, start  # noqa: F401  (fixture)


def get(client, rid):  # noqa: F811
    return client.get(f"/api/v1/requests/{rid}", headers=ADMIN).json()


def run_db(client, work):  # noqa: F811
    @in_first_organization
    async def go():
        async with client.app.state.sessions() as db:
            result = await work(db)
            await db.commit()
            return result
    return client.portal.call(go)


def test_amounts_are_exact_to_the_paisa(client):  # noqa: F811
    bad = client.post("/api/v1/workflows/warranty_refund_v1/runs", headers=APPROVER,
                      json={"order_id": "A", "proposed_amount": 10.005})
    assert bad.status_code == 422
    rid = start(client, 100.10)
    r = decide(client, rid, "EDIT_AND_APPROVE", modified_args=args(100.105), reason="x")
    assert r.status_code == 400 and "2 decimal" in r.text
    # Exactly 20% more. Binary floating point would have refused this.
    r = decide(client, rid, "EDIT_AND_APPROVE", modified_args=args(120.12), reason="x")
    assert r.status_code == 200, r.text


def test_each_decision_records_the_rules_it_was_checked_against(client):  # noqa: F811
    url = "/api/v1/policies/issue_refund"
    first = start(client)
    decide(client, first, "APPROVE")
    client.put(url, headers=ADMIN, json={"rules": [
        {"field": "refund_amount", "rule": "max", "value": 9000}]})
    second = start(client)
    decide(client, second, "APPROVE")

    history = client.get(url + "/history", headers=ADMIN).json()
    assert [h["changed_by"] for h in history] == ["admin", "SYSTEM"]
    assert get(client, first)["policy_version"] == history[1]["version"]
    assert get(client, second)["policy_version"] == history[0]["version"]
    assert client.get(url + "/history", headers=APPROVER).status_code == 403


def test_a_copied_sign_in_token_ends_the_sign_in(client, monkeypatch):  # noqa: F811
    client.post("/api/v1/auth/login", json={"username": "auditor", "password": "langgate-dev"})
    stolen = client.cookies.get(auth.COOKIE)
    assert client.post("/api/v1/auth/refresh").status_code == 200
    newest = client.cookies.get(auth.COOKIE)

    def use(token):
        client.cookies.clear()
        return client.post("/api/v1/auth/refresh",
                           headers={"Cookie": f"{auth.COOKIE}={token}"}).status_code

    assert use(stolen) == 200  # within the grace time, as with two open tabs
    monkeypatch.setattr(auth, "REUSE_GRACE_SECONDS", -1)
    assert use(stolen) == 401
    assert use(newest) == 401  # the whole sign-in ended
    assert "SESSION_REUSED" in client.get("/api/v1/audit-logs", headers=ADMIN).text


def test_an_alert_is_kept_until_it_is_delivered(client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("WEBHOOK_URL", "http://hook")
    sent, up = [], False

    async def send_one(channel, payload):
        sent.append(channel)
        return up

    monkeypatch.setattr(notify, "send_one", send_one)

    async def waiting(db):
        return (await db.scalars(select(Notification))).all()

    async def due(db):
        await db.execute(update(Notification).values(next_try=0))

    start(client, 900)  # HIGH risk
    client.portal.call(asyncio.sleep, 0.2)
    assert len(run_db(client, waiting)) == 1
    up = True
    run_db(client, due)
    client.portal.call(notify.send_due, client.app.state.sessions)
    assert not run_db(client, waiting) and len(sent) == 2
