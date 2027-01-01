"""M0.3: one rule for "due soon", and one warning per request, whoever is running."""
import asyncio
import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import select, text, update

from app import filters, sla, tenant
from app.db import AgentKey, AuditLog, Base, HITLRequest, SlaWarning
from test_api import ADMIN, client  # noqa: F401  (client is a fixture)
from test_intake_recovery import database
from test_orders_agents import action, agent
from test_tenants import mail, make_agent, sign_up  # noqa: F401  (mail is a fixture)

LEVELS = ("LOW", "MEDIUM", "HIGH", "CRITICAL")
# The last quarter of each default limit, and never more than 15 minutes.
WINDOW = {"LOW": 900, "MEDIUM": 900, "HIGH": 900, "CRITICAL": 225}


class Recorder:
    def __init__(self):
        self.events = []

    async def publish(self, event):
        self.events.append(event)

    async def close(self):
        pass

    def warnings(self):
        return [(e.get("org"), e["request_id"]) for e in self.events if e["type"] == "SLA_WARNING"]


def create(client, headers, level="MEDIUM", ident="t-1"):  # noqa: F811
    r = client.post("/api/v1/agent/actions", headers=headers,
                    json=action(external_id=ident, risk_level=level))
    assert r.status_code == 201, r.text
    return r.json()["request_id"]


def low_floor(client):  # noqa: F811
    async def change(db):
        (await db.scalar(select(AgentKey))).min_risk = "LOW"

    database(client, change)


def leave(client, rid, seconds):  # noqa: F811
    """Move the request's creation so that this many seconds of its time limit remain."""
    async def run():
        with tenant.system():
            async with client.app.state.sessions() as db:
                row = await db.scalar(select(HITLRequest).where(HITLRequest.id == rid))
                then = datetime.now(timezone.utc) - timedelta(
                    seconds=sla.seconds_for(row.risk_level) - seconds)
                await db.execute(update(HITLRequest).where(HITLRequest.id == rid)
                                 .values(created_at=then.isoformat()))
                await db.commit()

    client.portal.call(run)


def listed(client, state, headers=ADMIN):  # noqa: F811
    page = client.get(f"/api/v1/requests?status=PENDING&sla_status={state}", headers=headers).json()
    return {r["id"] for r in page}


def reported(client, headers=ADMIN):  # noqa: F811
    return client.get("/api/v1/reports", headers=headers).json()["due_soon_now"]


def sweep(client, *states):  # noqa: F811
    async def run():
        await asyncio.gather(*(sla.sweep(s) for s in states or [client.app.state]))

    client.portal.call(run)


def another_worker(client):  # noqa: F811
    """A second API process: the same database and workflow, its own memory."""
    state = client.app.state
    return SimpleNamespace(sessions=state.sessions, graph=state.graph, broker=state.broker)


@pytest.mark.parametrize("level", LEVELS)
def test_reports_queue_and_warnings_agree_on_both_sides(client, monkeypatch, level):  # noqa: F811
    seen = Recorder()
    monkeypatch.setattr(client.app.state, "broker", seen)
    monkeypatch.setenv("ESCALATE_AT", "0")  # only the time limit is under test
    headers = agent(client)
    low_floor(client)
    early, soon, late = (create(client, headers, level, name) for name in ("a", "b", "c"))
    leave(client, early, WINDOW[level] + 60)
    leave(client, soon, WINDOW[level] - 30)
    leave(client, late, -30)
    assert listed(client, "due_soon") == {soon}
    assert listed(client, "breached") == {late}
    assert reported(client) == 1
    sweep(client)
    sweep(client)
    assert seen.warnings() == [("default", soon)]


def test_each_organization_is_warned_once_however_often_it_is_swept(client, mail, monkeypatch):  # noqa: F811
    seen = Recorder()
    monkeypatch.setattr(client.app.state, "broker", seen)
    monkeypatch.setenv("ESCALATE_AT", "0")
    acme = sign_up(client, mail, "owner@acme.test", "Acme")
    ours = create(client, agent(client), "HIGH")
    theirs = create(client, make_agent(client, acme), "HIGH")
    leave(client, ours, 300)
    leave(client, theirs, 200)
    for _ in range(4):
        sweep(client)
    assert sorted(r for _, r in seen.warnings()) == sorted([ours, theirs])
    assert len({org for org, _ in seen.warnings()}) == 2


def test_two_workers_give_one_warning_escalation_and_expiry(client, monkeypatch):  # noqa: F811
    seen = Recorder()
    monkeypatch.setattr(client.app.state, "broker", seen)
    rid = create(client, agent(client), "HIGH")
    leave(client, rid, 300)
    workers = (another_worker(client), another_worker(client))
    sweep(client, *workers)
    sweep(client, *workers)
    assert len(seen.warnings()) == 1
    leave(client, rid, -1)
    sweep(client, *workers)
    sweep(client, *workers)

    async def logged(db):
        return [r.event_type for r in await db.scalars(select(AuditLog).where(
            AuditLog.request_id == rid).order_by(AuditLog.seq_id))]

    assert database(client, logged) == ["CREATED", "ESCALATED", "EXPIRED"]
    assert len(seen.warnings()) == 1


def test_a_restart_does_not_warn_again(client, monkeypatch):  # noqa: F811
    seen = Recorder()
    monkeypatch.setattr(client.app.state, "broker", seen)
    monkeypatch.setenv("ESCALATE_AT", "0")
    rid = create(client, agent(client), "HIGH")
    leave(client, rid, 300)
    sweep(client, another_worker(client))
    sweep(client, another_worker(client))  # knows nothing about the first
    assert [r for _, r in seen.warnings()] == [rid]


@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.parametrize("custom", [None, "7200"], ids=["default limit", "own limit"])
def test_the_exact_boundaries(client, monkeypatch, level, custom):  # noqa: F811
    """One microsecond either side, with the clock held still, in Python and in the database."""
    if custom:
        monkeypatch.setenv(f"SLA_{level}_SECONDS", custom)
    limit = int(custom or sla.DEFAULT_SECONDS[level])
    window = min(900, limit / 4)
    now = datetime(2030, 6, 15, 12, 0, 0, tzinfo=timezone.utc)
    step = 0.000001
    remaining = {"just outside": window + step, "window opens": window, "nearly": step,
                 "deadline": 0, "late": -step}

    async def add(db):
        for name, left in remaining.items():
            created = now - timedelta(seconds=limit - left)
            db.add(HITLRequest(id=name, thread_id=name, checkpoint_id="c", workflow_name="w",
                               node_name="n", tool_name="t", risk_level=level, summary="s",
                               proposed_args={}, args_json_schema={}, editable_fields=[],
                               context_snapshot={}, created_by="test",
                               created_at=created.isoformat()))
        await db.flush()
        rows = (await db.scalars(select(HITLRequest))).all()
        found = {state: set(await db.scalars(
            select(HITLRequest.id).where(filters.by_time_limit(state, now))))
            for state in ("due_soon", "breached")}
        return found, {row.id for row in rows if sla.due_soon(row, now)}

    found, in_python = database(client, add)
    assert found["due_soon"] == in_python == {"window opens", "nearly"}
    assert found["breached"] == {"deadline", "late"}


def test_a_warning_record_is_removed_after_its_deadline(client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("ESCALATE_AT", "0")
    rid = create(client, agent(client), "HIGH")
    leave(client, rid, 300)
    sweep(client)

    async def records(db):
        return [(w.request_id, w.threshold) for w in await db.scalars(select(SlaWarning))]

    assert database(client, records) == [(rid, "DUE_SOON")]

    async def run_out(db):
        (await db.scalar(select(SlaWarning))).expires_at = 0

    database(client, run_out)
    leave(client, rid, -1)
    sweep(client)
    assert database(client, records) == []


@pytest.mark.skipif(not os.getenv("TEST_ALL_ON_POSTGRES"), reason="PostgreSQL only")
def test_the_database_keeps_every_tenant_table_apart(client):  # noqa: F811
    async def policies(db):
        return set(await db.scalars(text("SELECT tablename FROM pg_policies")))

    tables = {m.local_table.name for m in Base.registry.mappers if issubclass(m.class_, tenant.Tenant)}
    assert tables <= database(client, policies)
