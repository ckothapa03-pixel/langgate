"""M0.2: a failure partway through creating a request never duplicates or loses it."""
import asyncio
import time

import httpx
import pytest
from sqlalchemy import func, select

from app import audit, events, notify, policies, submissions, tenant
from app.db import AgentAction, AgentKey, AuditLog, ExecutionJob, HITLRequest, Notification
from app.runtime import refund_agent
from test_api import ADMIN, APPROVER, client, decide, start  # noqa: F401  (client is a fixture)
from test_orders_agents import action, agent
from test_tenants import mail, make_agent, sign_up  # noqa: F401  (mail is a fixture)

URL = "/api/v1/agent/actions"


def database(client, work):  # noqa: F811
    async def run():
        with tenant.use(tenant.DEFAULT):
            async with client.app.state.sessions() as db:
                result = await work(db)
                await db.commit()
                return result
    return client.portal.call(run)


def made(client):  # noqa: F811
    """(requests, creation records, execution jobs)"""
    async def count(db):
        return (await db.scalar(select(func.count()).select_from(HITLRequest)),
                await db.scalar(select(func.count()).select_from(AuditLog)
                                .where(AuditLog.event_type == "CREATED")),
                await db.scalar(select(func.count()).select_from(ExecutionJob)))
    return database(client, count)


def break_once(monkeypatch, owner, name):
    """The next call of owner.name fails, as if the server hit an error right there."""
    real, calls = getattr(owner, name), []

    async def broken(*args, **kwargs):
        if not calls:
            calls.append(1)
            raise RuntimeError(f"injected failure in {name}")
        return await real(*args, **kwargs)

    monkeypatch.setattr(owner, name, broken)
    return calls


def steps(client):  # noqa: F811
    return {"before the workflow": (client.app.state.graph, "ainvoke"),
            "after the checkpoint": (policies, "load"),
            "writing the audit record": (audit, "add"),
            "after the commit": (events, "publish")}


@pytest.mark.parametrize("step", ["before the workflow", "after the checkpoint",
                                  "writing the audit record", "after the commit"])
def test_a_retry_after_a_failure_gives_exactly_one_request(client, monkeypatch, step):  # noqa: F811
    mine = agent(client)
    failed = break_once(monkeypatch, *steps(client)[step])
    with pytest.raises(RuntimeError, match="injected"):
        client.post(URL, headers=mine, json=action())
    assert failed
    retry = client.post(URL, headers=mine, json=action())
    assert retry.status_code in (200, 201), retry.text
    assert client.post(URL, headers=mine, json=action()).json()["request_id"] == retry.json()["request_id"]
    assert made(client) == (1, 1, 0)
    assert client.get("/api/v1/audit-logs/verify", headers=ADMIN).json()["valid"]


@pytest.mark.parametrize("change", [
    {"risk_level": "CRITICAL"}, {"reason": "another reason"}, {"summary": "Another summary"},
    {"editable_fields": []}, {"args": {"amount": 201, "currency": "INR"}},
], ids=["risk", "reason", "summary", "editable fields", "args"])
def test_the_same_id_with_a_different_intent_conflicts(client, change):  # noqa: F811
    mine = agent(client)
    base = action(args={"amount": 200, "currency": "INR"}, editable_fields=["amount"])
    assert client.post(URL, headers=mine, json=base).status_code == 201
    assert client.post(URL, headers=mine, json={**base, **change}).status_code == 409
    assert made(client) == (1, 1, 0)


def test_the_same_intent_written_differently_is_not_a_conflict(client):  # noqa: F811
    mine = agent(client)
    base = action(args={"amount": 200, "currency": "INR"}, editable_fields=["amount", "currency"])
    assert client.post(URL, headers=mine, json=base).status_code == 201
    same = {**base, "args": {"currency": "INR", "amount": 200.0},
            "editable_fields": ["currency", "amount"]}
    assert client.post(URL, headers=mine, json=same).status_code == 200


def test_a_failed_id_still_belongs_to_the_first_intent(client, monkeypatch):  # noqa: F811
    mine = agent(client)
    break_once(monkeypatch, policies, "load")
    with pytest.raises(RuntimeError):
        client.post(URL, headers=mine, json=action())
    assert client.post(URL, headers=mine, json=action(reason="changed")).status_code == 409
    assert made(client) == (0, 0, 0)


def test_submissions_at_the_same_moment_make_one_request(client):  # noqa: F811
    mine = agent(client)

    async def together():
        transport = httpx.ASGITransport(app=client.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            return await asyncio.gather(*(c.post(URL, headers=mine, json=action()) for _ in range(5)))

    codes = [r.status_code for r in client.portal.call(together)]
    assert set(codes) <= {200, 201, 409} and codes.count(201) == 1, codes
    assert made(client) == (1, 1, 0)


def test_a_form_request_is_saved_with_its_audit_record_or_not_at_all(client, monkeypatch):  # noqa: F811
    break_once(monkeypatch, audit, "add")
    with pytest.raises(RuntimeError):
        client.post("/api/v1/workflows/warranty_refund_v1/runs", headers=APPROVER,
                    json={"order_id": "CSO-98421", "proposed_amount": 400})
    assert made(client) == (0, 0, 0)


def test_the_alert_is_stored_with_the_request(client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("WEBHOOK_URL", "http://receiver.invalid")

    async def not_yet(sessions):
        pass

    monkeypatch.setattr(notify, "send_due", not_yet)
    mine = agent(client)
    break_once(monkeypatch, audit, "add")
    with pytest.raises(RuntimeError):
        client.post(URL, headers=mine, json=action())

    async def alerts(db):
        return [row.payload for row in await db.scalars(select(Notification))]

    assert database(client, alerts) == []
    rid = client.post(URL, headers=mine, json=action()).json()["request_id"]
    client.post(URL, headers=mine, json=action())
    assert [(p["request_id"], p["event_id"]) for p in database(client, alerts)] == [
        (rid, f"{rid}:REQUEST_CREATED")]


def reservation(client, **values):  # noqa: F811
    """Read the only reservation, or change it."""
    async def work(db):
        row = await db.scalar(select(AgentAction))
        for name, value in values.items():
            setattr(row, name, value)
        return row
    return database(client, work)


def sweep(client):  # noqa: F811
    client.portal.call(submissions.sweep, client.app.state)


def interrupted(client, monkeypatch):  # noqa: F811
    """An agent whose first submission failed after the checkpoint."""
    mine = agent(client)
    break_once(monkeypatch, policies, "load")
    with pytest.raises(RuntimeError):
        client.post(URL, headers=mine, json=action())
    assert made(client) == (0, 0, 0)
    return mine


def test_a_failure_halfway_through_the_graph_recovers(client, monkeypatch):  # noqa: F811
    mine = agent(client)
    real, calls = refund_agent.HITLInterruptPayload, []

    def broken(**values):
        if not calls:
            calls.append(1)
            raise RuntimeError("injected failure inside the approval node")
        return real(**values)

    monkeypatch.setattr(refund_agent, "HITLInterruptPayload", broken)
    with pytest.raises(RuntimeError, match="injected"):
        client.post(URL, headers=mine, json=action())
    assert client.post(URL, headers=mine, json=action()).status_code == 201
    assert made(client) == (1, 1, 0)


def test_the_sweep_finishes_what_the_agent_never_retried(client, monkeypatch):  # noqa: F811
    mine = interrupted(client, monkeypatch)
    sweep(client)
    sweep(client)
    assert made(client) == (1, 1, 0)
    assert client.get(f"{URL}/t-1", headers=mine).json()["status"] == "PENDING"
    assert client.post(URL, headers=mine, json=action()).status_code == 200
    left = reservation(client)
    assert left.payload is None and left.lease_until == 0
    rid = client.get(f"{URL}/t-1", headers=mine).json()["request_id"]
    assert decide(client, rid, "APPROVE").status_code == 200  # the saved checkpoint is usable
    assert client.get(f"{URL}/t-1", headers=mine).json()["status"] == "APPROVED"


def test_a_crashed_worker_is_taken_over_only_after_its_lease(client, monkeypatch):  # noqa: F811
    mine = interrupted(client, monkeypatch)
    reservation(client, lease_until=time.time() + 60)  # still held, as by a live worker
    assert client.post(URL, headers=mine, json=action()).status_code == 409
    sweep(client)
    assert made(client) == (0, 0, 0)
    reservation(client, lease_until=time.time() - 1)
    assert client.post(URL, headers=mine, json=action()).status_code == 201
    assert made(client) == (1, 1, 0)


def test_the_sweep_respects_stops_and_gives_up(client, monkeypatch):  # noqa: F811
    mine = interrupted(client, monkeypatch)
    stop = lambda on: client.post("/api/v1/emergency-stop", headers=ADMIN,  # noqa: E731
                                  json={"enabled": on, "reason": "test"})
    assert stop(True).status_code == 200
    sweep(client)
    assert client.post(URL, headers=mine, json=action()).status_code == 423
    assert made(client) == (0, 0, 0)
    assert stop(False).status_code == 200
    reservation(client, attempts=submissions.MAX_ATTEMPTS)
    sweep(client)
    assert made(client) == (0, 0, 0)
    assert client.post(URL, headers=mine, json=action()).status_code == 201  # the agent still can


@pytest.mark.parametrize("now", [{"stopped": True}, {"active": False}, {"expires_at": 1.0},
                                 {"tools": ["something_else"]}],
                         ids=["stopped", "disabled", "expired", "tool removed"])
def test_the_sweep_does_nothing_the_agent_may_no_longer_do(client, monkeypatch, now):  # noqa: F811
    interrupted(client, monkeypatch)

    async def change(db):
        key = await db.scalar(select(AgentKey))
        for name, value in now.items():
            setattr(key, name, value)

    database(client, change)
    sweep(client)
    assert made(client) == (0, 0, 0)


def test_actions_saved_before_this_change_still_work(client):  # noqa: F811
    mine = agent(client)
    first = client.post(URL, headers=mine, json=action()).json()
    reservation(client, fingerprint=None, request_id=None)
    again = client.post(URL, headers=mine, json=action(reason="worded differently"))
    assert again.status_code == 200 and again.json()["request_id"] == first["request_id"]
    assert client.post(URL, headers=mine, json=action(args={"amount": 1})).status_code == 409


def test_an_unfinished_reservation_from_before_this_change(client):  # noqa: F811
    mine = agent(client)

    async def add(db):
        db.add(AgentAction(agent="billing", external_id="t-1", thread_id="agt_old",
                           created_at=time.time()))

    database(client, add)
    assert client.post(URL, headers=mine, json=action()).status_code == 409
    reservation(client, created_at=time.time() - 120)
    assert client.post(URL, headers=mine, json=action()).status_code == 201
    assert made(client) == (1, 1, 0)


def test_two_organizations_with_the_same_id_recover_separately(client, mail, monkeypatch):  # noqa: F811
    acme = sign_up(client, mail, "owner@acme.test", "Acme")
    theirs, ours = make_agent(client, acme), agent(client)
    for headers in (ours, theirs):
        break_once(monkeypatch, policies, "load")
        with pytest.raises(RuntimeError):
            client.post(URL, headers=headers, json=action())
    sweep(client)
    a = client.get(f"{URL}/t-1", headers=ours).json()["request_id"]
    b = client.get(f"{URL}/t-1", headers=theirs).json()["request_id"]
    assert a != b
    assert client.get(f"/api/v1/requests/{b}", headers=ADMIN).status_code == 404
    assert client.get(f"/api/v1/requests/{a}", headers=acme).status_code == 404
    assert client.get(f"/api/v1/requests/{b}", headers=acme).status_code == 200
    assert client.get("/api/v1/audit-logs/verify", headers=ADMIN).json()["valid"]


def test_a_failed_reopen_leaves_nothing_behind(client, monkeypatch):  # noqa: F811
    rid = start(client)
    assert decide(client, rid, "REJECT", reason="no").status_code == 200
    thread = client.get(f"/api/v1/requests/{rid}", headers=ADMIN).json()["thread_id"]
    history = client.get(f"/api/v1/threads/{thread}/history", headers=ADMIN).json()
    body = {"checkpoint_id": next(s["checkpoint_id"] for s in history if s["rewindable"]),
            "reason": "try again"}

    async def count(db):
        return (await db.scalar(select(func.count()).select_from(HITLRequest)),
                await db.scalar(select(func.count()).select_from(AuditLog)
                                .where(AuditLog.event_type == "REWOUND")))

    break_once(monkeypatch, audit, "add")
    with pytest.raises(RuntimeError):
        client.post(f"/api/v1/threads/{thread}/rewind", headers=ADMIN, json=body)
    assert database(client, count) == (1, 0)
    assert client.post(f"/api/v1/threads/{thread}/rewind", headers=ADMIN,
                       json=body).status_code == 201
    assert database(client, count) == (2, 1)


def set_floor(client, level):  # noqa: F811
    async def change(db):
        (await db.scalar(select(AgentKey))).min_risk = level

    database(client, change)


def risk(client, rid):  # noqa: F811
    return client.get(f"/api/v1/requests/{rid}", headers=ADMIN).json()["risk_level"]


@pytest.mark.parametrize("finisher", ["retry", "sweep"])
def test_a_raised_minimum_risk_applies_to_a_saved_checkpoint(client, monkeypatch, finisher):  # noqa: F811
    mine = agent(client)
    set_floor(client, "LOW")
    break_once(monkeypatch, policies, "load")  # the checkpoint now says LOW
    with pytest.raises(RuntimeError):
        client.post(URL, headers=mine, json=action(risk_level="LOW"))
    set_floor(client, "HIGH")
    if finisher == "sweep":
        sweep(client)
    else:
        assert client.post(URL, headers=mine, json=action(risk_level="LOW")).status_code == 201
    assert risk(client, client.get(f"{URL}/t-1", headers=mine).json()["request_id"]) == "HIGH"


def test_a_reopened_action_follows_the_current_minimum_risk(client):  # noqa: F811
    mine = agent(client)
    set_floor(client, "LOW")
    rid = client.post(URL, headers=mine, json=action(risk_level="LOW")).json()["request_id"]
    assert decide(client, rid, "REJECT", reason="no").status_code == 200
    set_floor(client, "CRITICAL")
    thread = client.get(f"/api/v1/requests/{rid}", headers=ADMIN).json()["thread_id"]
    history = client.get(f"/api/v1/threads/{thread}/history", headers=ADMIN).json()
    reopened = client.post(f"/api/v1/threads/{thread}/rewind", headers=ADMIN, json={
        "checkpoint_id": next(s["checkpoint_id"] for s in history if s["rewindable"]),
        "reason": "try again"})
    assert reopened.status_code == 201, reopened.text
    assert risk(client, reopened.json()["request_id"]) == "CRITICAL"


def during_creation(monkeypatch, meanwhile):
    """Run `meanwhile` once, while the first worker is between the checkpoint and the save."""
    real, done = policies.load, []

    async def slow(sessions):
        if not done:
            done.append(1)
            await meanwhile()
        return await real(sessions)

    monkeypatch.setattr(policies, "load", slow)


async def expire_and_claim(client):  # noqa: F811
    sessions = client.app.state.sessions
    async with sessions() as db:
        (await db.scalar(select(AgentAction))).lease_until = time.time() - 1
        await db.commit()
    return await submissions.claim(sessions, "billing", "t-1")


def test_a_worker_that_lost_its_lease_cannot_save_or_release(client, monkeypatch):  # noqa: F811
    mine = agent(client)
    newer = []

    async def another_takes_over():
        newer.append(await expire_and_claim(client))

    during_creation(monkeypatch, another_takes_over)
    late = client.post(URL, headers=mine, json=action())
    assert late.status_code == 409, late.text
    assert made(client) == (0, 0, 0)
    left = reservation(client)
    assert left.lease_until == newer[0] and left.payload  # the newer worker still holds it
    reservation(client, lease_until=0)
    assert client.post(URL, headers=mine, json=action()).status_code == 201
    assert made(client) == (1, 1, 0)


def test_a_late_worker_returns_the_request_the_newer_one_made(client, monkeypatch):  # noqa: F811
    mine = agent(client)
    newer = []

    async def another_finishes():
        lease = await expire_and_claim(client)
        newer.append(await submissions.complete(client.app.state, "billing", "t-1", lease))

    during_creation(monkeypatch, another_finishes)
    late = client.post(URL, headers=mine, json=action())
    assert late.status_code == 201, late.text
    assert late.json()["request_id"] == newer[0]["request_id"]
    assert made(client) == (1, 1, 0)


def test_a_workflow_run_again_after_the_save_cannot_be_approved(client):  # noqa: F811
    """A stuck worker could run the graph again after another worker saved the request."""
    mine = agent(client)
    rid = client.post(URL, headers=mine, json=action()).json()["request_id"]
    thread = client.get(f"/api/v1/requests/{rid}", headers=ADMIN).json()["thread_id"]

    async def again():
        config = {"configurable": {"thread_id": thread}}
        state = await client.app.state.graph.aget_state(config)
        await client.app.state.graph.ainvoke({"external": state.values["external"]}, config)

    client.portal.call(again)
    decide(client, rid, "APPROVE")
    seen = client.get(f"{URL}/t-1", headers=mine).json()
    assert seen["status"] not in ("APPROVED", "EDITED") and seen["args"] is None
