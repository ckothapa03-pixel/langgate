"""Time limits per risk level. An overdue request expires and its action never runs."""
import logging
import os
import time
from datetime import datetime, timedelta, timezone

from langgraph.types import Command
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from . import tenant
from . import audit, events, notify, telemetry
from .db import HITLRequest, SlaWarning, now_iso

DEFAULT_SECONDS = {"CRITICAL": 15 * 60, "HIGH": 60 * 60, "MEDIUM": 4 * 3600, "LOW": 24 * 3600}
REASON = "Nobody decided within the time limit"
DUE_SOON = "DUE_SOON"  # the only threshold that needs its own record; see warn()
MAX_WINDOW = 15 * 60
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


def window_seconds(level: str) -> float:
    """How long before its deadline a request is "due soon": the last quarter of its limit,
    and never more than 15 minutes. Reports, queue filters and warnings all use this."""
    return min(MAX_WINDOW, seconds_for(level) / 4)


def due_soon(row: HITLRequest, now: datetime | None = None) -> bool:
    left = (deadline(row) - (now or datetime.now(timezone.utc))).total_seconds()
    return 0 < left <= window_seconds(row.risk_level)


def due_soon_created(level: str, now: datetime) -> tuple[datetime, datetime]:
    """The same rule for a database query: created after the first, no later than the second."""
    oldest = now - timedelta(seconds=seconds_for(level))
    return oldest, oldest + timedelta(seconds=window_seconds(level))


async def warn(state, rows: list):
    """Tell open screens once about each of one organization's requests that is nearly out of
    time. What was announced is kept in the database, so neither a restart nor a second API
    copy announces it again."""
    now = datetime.now(timezone.utc)
    soon = {row.id: row for row in rows if due_soon(row, now)}
    if not soon:
        return
    async with state.sessions() as db:
        done = set(await db.scalars(select(SlaWarning.request_id).where(
            SlaWarning.threshold == DUE_SOON, SlaWarning.request_id.in_(soon))))
    for request_id, row in soon.items():
        if request_id in done:
            continue
        async with state.sessions() as db:
            db.add(SlaWarning(request_id=request_id, threshold=DUE_SOON,
                              expires_at=deadline(row).timestamp()))
            try:
                await db.commit()
            except IntegrityError:  # another copy is announcing it
                continue
        await events.publish(state.broker, "SLA_WARNING", request_id)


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
            # A warning's record is no use once its deadline has passed.
            await db.execute(delete(SlaWarning).where(SlaWarning.expires_at <= time.time()))
            await db.commit()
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
            try:
                await warn(state, [r for r in rows if r.org_id == org_id])
            except Exception:
                log.exception("Could not send time limit warnings")
