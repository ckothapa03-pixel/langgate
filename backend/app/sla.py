"""Time limits per risk level. An overdue request expires and its action never runs."""
import logging
import os
from datetime import datetime, timedelta, timezone

from langgraph.types import Command
from sqlalchemy import select, update

from . import tenant
from . import audit, events, notify, telemetry
from .db import HITLRequest, now_iso

DEFAULT_SECONDS = {"CRITICAL": 15 * 60, "HIGH": 60 * 60, "MEDIUM": 4 * 3600, "LOW": 24 * 3600}
REASON = "Nobody decided within the time limit"
log = logging.getLogger("langgate.sla")


def seconds_for(level: str) -> int:
    return int(os.getenv(f"SLA_{level}_SECONDS") or DEFAULT_SECONDS[level])


def deadline(row: HITLRequest) -> datetime:
    return datetime.fromisoformat(row.created_at) + timedelta(seconds=seconds_for(row.risk_level))


def overdue(row: HITLRequest) -> bool:
    return datetime.now(timezone.utc) >= deadline(row)


async def expire(state, row: HITLRequest):
    # Same lock as a human decision, so a reviewer and the timer cannot both win.
    async with state.sessions() as db:
        result = await db.execute(
            update(HITLRequest)
            .where(HITLRequest.id == row.id, HITLRequest.status == "PENDING",
                   HITLRequest.version == row.version)
            .values(status="RESUMING", version=HITLRequest.version + 1))
        await db.commit()
    if result.rowcount != 1:
        return

    await audit.append(state.sessions, request_id=row.id, thread_id=row.thread_id,
                       event_type="EXPIRED", actor_id="SYSTEM",
                       before_state=row.proposed_args, reason=REASON)
    status = "EXPIRED"
    try:
        # Resume with REJECT so the workflow ends without running the tool.
        with telemetry.span("workflow.expire", row.thread_id, request_id=row.id):
            await state.graph.ainvoke(
                Command(resume={"action": "REJECT", "reviewer_id": "SYSTEM",
                                "reason": REASON, "decided_at": now_iso()}),
                {"configurable": {"thread_id": row.thread_id}})
    except Exception as exc:
        status = "FAILED"
        await audit.append(state.sessions, request_id=row.id, thread_id=row.thread_id,
                           event_type="FAILED", actor_id="SYSTEM", reason=str(exc))

    async with state.sessions() as db:
        await db.execute(update(HITLRequest).where(HITLRequest.id == row.id).values(
            status=status, decided_by="SYSTEM", decision_reason=REASON, decided_at=now_iso()))
        await db.commit()
    await events.publish(state.broker, "REQUEST_UPDATED", row.id)
    await notify.alert(state.sessions, "SLA_BREACHED", row)


def due_soon(row: HITLRequest) -> bool:
    # The last quarter of the limit, and never more than 15 minutes.
    window = min(15 * 60, seconds_for(row.risk_level) / 4)
    return 0 < (deadline(row) - datetime.now(timezone.utc)).total_seconds() <= window


async def warn(state, rows: list):
    """Tell open screens once about each request that is nearly out of time."""
    warned = getattr(state, "warned", set())
    soon = {row.id for row in rows if due_soon(row)}
    for request_id in soon - warned:
        await events.publish(state.broker, "SLA_WARNING", request_id)
    state.warned = soon


def needs_escalation(row: HITLRequest) -> bool:
    """Waiting longer than a set share of its time limit (ESCALATE_AT, half by default)."""
    share = float(os.getenv("ESCALATE_AT") or 0.5)
    if row.escalated_at or not 0 < share < 1 or overdue(row):
        return False
    created = datetime.fromisoformat(row.created_at)
    waited = (datetime.now(timezone.utc) - created).total_seconds()
    return waited >= seconds_for(row.risk_level) * share


async def escalate(state, row: HITLRequest):
    # Only one API copy wins, and a request decided meanwhile is left alone.
    # The version stays the same, so a reviewer's open form still works.
    async with state.sessions() as db:
        result = await db.execute(
            update(HITLRequest)
            .where(HITLRequest.id == row.id, HITLRequest.status == "PENDING",
                   HITLRequest.escalated_at.is_(None))
            .values(escalated_at=now_iso()))
        await db.commit()
    if result.rowcount != 1:
        return
    await audit.append(state.sessions, request_id=row.id, thread_id=row.thread_id,
                       event_type="ESCALATED", actor_id="SYSTEM",
                       reason="Still waiting for a decision")
    await events.publish(state.broker, "REQUEST_UPDATED", row.id)
    await notify.alert(state.sessions, "ESCALATED", row, every_level=True)


async def sweep(state):
    with tenant.system():
        await _sweep(state)


async def _sweep(state):
    async with state.sessions() as db:
        with tenant.system():
            rows = (await db.scalars(
                select(HITLRequest).where(HITLRequest.status == "PENDING"))).all()
    for row in rows:
        tenant.current.set(row.org_id)
        if overdue(row):
            try:
                await expire(state, row)
            except Exception:
                log.exception("Could not expire request %s", row.id)
        elif needs_escalation(row):
            try:
                await escalate(state, row)
            except Exception:
                log.exception("Could not escalate request %s", row.id)
    for org_id in {r.org_id for r in rows}:
        with tenant.use(org_id):
            await warn(state, [r for r in rows if r.org_id == org_id])
