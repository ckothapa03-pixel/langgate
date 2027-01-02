"""Repair requests left in RESUMING, for example after a crash mid-approval.

It never re-runs the tool: a crash can happen after the money moved but before
the checkpoint was saved, so an uncertain case goes to a person.
"""
import asyncio
import logging
import os
import time

from sqlalchemy import select, update

from . import audit, events, execution, notify, sla, submissions, tenant
from .db import AuditLog, ExecutionJob, HITLRequest

STUCK_AFTER = float(os.getenv("STUCK_AFTER_SECONDS", "120"))
CHECK_EVERY = 30
DECISIONS = ("APPROVED", "EDITED", "REJECTED", "EXPIRED")
log = logging.getLogger("langgate.recovery")


async def recover(state, row: HITLRequest):
    async with state.sessions() as db:
        job = await db.get(ExecutionJob, row.id)
    if job:
        await execution.recover_job(state, row, job)
        return
    # No job: an expiry, or a request from before jobs existed.
    async with state.sessions() as db:
        decision = await db.scalar(
            select(AuditLog)
            .where(AuditLog.request_id == row.id, AuditLog.event_type.in_(DECISIONS))
            .order_by(AuditLog.seq_id.desc()).limit(1))
    snapshot = await state.graph.aget_state({"configurable": {"thread_id": row.thread_id}})

    if decision is None:
        # The graph is resumed only after the decision is logged, so nothing ran.
        values = {"status": "PENDING", "idempotency_key": None,
                  "execution_status": "NOT_RUN"}
        event, note = "RELEASED", "Interrupted before the decision was recorded"
    elif not snapshot.next:
        # The workflow finished; only our status update was lost.
        values = {"status": decision.event_type, "final_args": decision.after_state,
                  "execution_status": execution.execution_status(
                      row, "REJECT" if decision.event_type in ("REJECTED", "EXPIRED") else "APPROVE",
                      decision.event_type, execution.evidence(snapshot.values)),
                  "decided_by": decision.actor_id, "decision_reason": decision.reason}
        if execution.evidence(snapshot.values) == "service":
            values["outcome_source"] = "service"
        event, note = "RECOVERED", "Workflow had finished; status restored"
    else:
        nothing_ran = decision.event_type in ("REJECTED", "EXPIRED")
        note = ("Interrupted before the workflow ended" if nothing_ran else
                "Interrupted: check whether the action ran before doing it by hand")
        event = "FAILED" if nothing_ran else "UNKNOWN"
        values = {"status": event, "execution_status": "NOT_RUN" if nothing_ran else "UNKNOWN",
                  "decided_by": decision.actor_id, "decision_reason": note,
                  "final_args": decision.after_state}

    async with state.sessions() as db:
        result = await db.execute(
            update(HITLRequest)
            .where(HITLRequest.id == row.id, HITLRequest.status == "RESUMING",
                   HITLRequest.version == row.version)
            .values(**values))
        await db.commit()
    if result.rowcount == 1:  # another replica may have handled it
        await audit.append(state.sessions, request_id=row.id, thread_id=row.thread_id,
                           event_type=event, actor_id="SYSTEM", reason=note)
        await events.publish(state.broker, "REQUEST_UPDATED", row.id)


async def sweep(state, first_seen: dict, stuck_after: float = STUCK_AFTER):
    """Recover requests that have stayed in RESUMING for stuck_after seconds."""
    async with state.sessions() as db:
        with tenant.system():
            rows = (await db.scalars(
                select(HITLRequest).where(HITLRequest.status == "RESUMING"))).all()
    now = time.monotonic()
    for key in set(first_seen) - {(r.id, r.version) for r in rows}:
        del first_seen[key]
    for row in rows:
        if now - first_seen.setdefault((row.id, row.version), now) >= stuck_after:
            try:
                with tenant.use(row.org_id):
                    await recover(state, row)
            except Exception:
                log.exception("Could not recover request %s", row.id)


async def run(state):
    first_seen: dict = {}
    while True:
        try:
            await sweep(state, first_seen)
            await execution.retry_due(state)
            await execution.reconcile(state)
            await sla.sweep(state)
            await submissions.sweep(state)
            await notify.send_due(state.sessions)
        except Exception:
            log.exception("Recovery sweep failed")
        await asyncio.sleep(CHECK_EVERY)
