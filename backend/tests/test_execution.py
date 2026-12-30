import asyncio

import httpx
import pytest
from sqlalchemy import select, update

from conftest import in_first_organization
from app import actions, execution, recovery
from app.db import ExecutionJob, HITLRequest, OrderLock
from test_api import ADMIN, APPROVER, args, client, decide, start  # noqa: F401  (fixture)


@pytest.fixture(autouse=True)
def one_per_order(monkeypatch):
    monkeypatch.setenv("ALLOW_REPEAT_ACTIONS", "false")


def status(client, rid):  # noqa: F811
    return client.get(f"/api/v1/requests/{rid}", headers=ADMIN).json()["status"]


def resolve(client, rid, outcome, headers=ADMIN, **body):  # noqa: F811
    return client.post(f"/api/v1/requests/{rid}/resolve", headers=headers,
                       json={"outcome": outcome, "reason": "checked the bank", **body})


def fails(error):
    def execute(*a, **k):
        raise error
    return execute


def rows(client, model):  # noqa: F811
    @in_first_organization
    async def read():
        async with client.app.state.sessions() as db:
            return (await db.scalars(select(model))).all()
    return client.portal.call(read)


def chain_ok(client):  # noqa: F811
    return client.get("/api/v1/audit-logs/verify", headers=ADMIN).json()["valid"]


def unknown(client, monkeypatch):  # noqa: F811
    real = actions.execute
    rid = start(client)
    monkeypatch.setattr(actions, "execute", fails(actions.ActionError("No answer.")))
    assert decide(client, rid, "APPROVE").status_code == 502
    monkeypatch.setattr(actions, "execute", real)
    assert status(client, rid) == "UNKNOWN"
    return rid


def test_an_order_is_refunded_only_once(client):  # noqa: F811
    first, second = start(client), start(client)
    assert decide(client, first, "APPROVE").status_code == 200
    again = decide(client, second, "APPROVE")
    assert again.status_code == 409 and "already" in again.text
    assert status(client, second) == "PENDING"  # nothing half saved
    assert decide(client, second, "REJECT", reason="duplicate").status_code == 200
    assert chain_ok(client) and not rows(client, ExecutionJob)


def test_a_refused_action_frees_the_order(client, monkeypatch):  # noqa: F811
    real = actions.execute
    first, second = start(client), start(client)
    monkeypatch.setattr(actions, "execute", fails(actions.ActionRefused("No.")))
    assert decide(client, first, "APPROVE").status_code == 502
    assert status(client, first) == "FAILED" and not rows(client, OrderLock)
    monkeypatch.setattr(actions, "execute", real)
    assert decide(client, second, "APPROVE").status_code == 200


def test_unknown_keeps_the_order_locked_until_resolved(client, monkeypatch):  # noqa: F811
    rid = unknown(client, monkeypatch)
    assert decide(client, start(client), "APPROVE").status_code == 409
    assert resolve(client, rid, "DONE", headers=APPROVER, reference="R1").status_code == 403
    assert resolve(client, rid, "DONE").status_code == 422  # needs the reference
    assert resolve(client, rid, "DONE", reference="R1").json()["status"] == "APPROVED"
    assert resolve(client, rid, "NOT_DONE").status_code == 409
    assert rows(client, OrderLock) and not rows(client, ExecutionJob) and chain_ok(client)


def test_confirmed_not_done_frees_the_order(client, monkeypatch):  # noqa: F811
    rid = unknown(client, monkeypatch)
    assert resolve(client, rid, "NOT_DONE").json()["status"] == "FAILED"
    assert decide(client, start(client), "APPROVE").status_code == 200


def test_retry_uses_the_same_key(client, monkeypatch):  # noqa: F811
    keys = []

    def execute(tool, arguments, key, **k):
        keys.append(key)
        if len(keys) == 1:
            raise actions.ActionError("No answer.")
        return "R2"

    monkeypatch.setattr(actions, "execute", execute)
    rid = start(client)
    assert decide(client, rid, "EDIT_AND_APPROVE", modified_args=args(250),
                  reason="partial").status_code == 502
    assert resolve(client, rid, "RETRY").json()["status"] == "EDITED"
    assert len(keys) == 2 and keys[0] == keys[1] and chain_ok(client)


@pytest.mark.parametrize("attempts,expected,ran", [(0, "APPROVED", 1), (1, "UNKNOWN", 0)])
def test_a_stopped_server_never_repeats_a_started_action(client, monkeypatch,  # noqa: F811
                                                        attempts, expected, ran):
    calls = []
    monkeypatch.setattr(actions, "execute", lambda *a, **k: calls.append(a) or "R1")

    async def stopped(state, request_id):
        return None  # the server "dies" right after saving the decision

    real = execution.run
    monkeypatch.setattr(execution, "run", stopped)
    rid = start(client)
    decide(client, rid, "APPROVE")
    monkeypatch.setattr(execution, "run", real)
    assert status(client, rid) == "RESUMING" and len(rows(client, ExecutionJob)) == 1

    @in_first_organization
    async def later():
        async with client.app.state.sessions() as db:
            await db.execute(update(ExecutionJob).values(attempts=attempts))
            await db.commit()
        await recovery.sweep(client.app.state, {}, stuck_after=0)
        await recovery.sweep(client.app.state, {}, stuck_after=0)

    client.portal.call(later)
    assert status(client, rid) == expected and len(calls) == ran and chain_ok(client)


def test_old_sign_ins_end_even_when_active(client, monkeypatch):  # noqa: F811
    from app import auth
    client.post("/api/v1/auth/login", json={"username": "auditor", "password": "langgate-dev"})
    assert client.post("/api/v1/auth/refresh").status_code == 200
    monkeypatch.setattr(auth, "MAX_SESSION_SECONDS", 0)
    assert client.post("/api/v1/auth/refresh").status_code == 401


@pytest.mark.parametrize("change", [{"checkpoint_id": "some-other-checkpoint"},
                                    {"proposed_args": args(1)}])
def test_nothing_runs_from_a_state_the_reviewer_did_not_see(client, monkeypatch, change):  # noqa: F811
    sent = []
    monkeypatch.setattr(actions, "execute", lambda *a, **k: sent.append(a))
    rid = start(client)

    @in_first_organization
    async def tamper():
        async with client.app.state.sessions() as db:
            await db.execute(update(HITLRequest).where(HITLRequest.id == rid).values(**change))
            await db.commit()

    client.portal.call(tamper)
    r = decide(client, rid, "APPROVE")
    assert r.status_code == 502 and "no longer matches" in r.text, r.text
    assert not sent and status(client, rid) == "FAILED"
    assert not rows(client, OrderLock) and chain_ok(client)
