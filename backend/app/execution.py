"""Carries out a recorded decision, and settles outcomes nobody confirmed.

The decision, its audit record and a job are saved in one transaction before anything
runs. A job that never started is safe to run later. A job that started and did not
finish is UNKNOWN: it is never repeated unless an admin asks for it.
"""
import asyncio
import logging
import os
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from langgraph.types import Command
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select, update

from . import actions, audit, events, notify, stop, telemetry, tenant
from .auth import require
from .db import ExecutionAttempt, ExecutionJob, HITLRequest, OrderLock, now_iso

EVENTS = {"APPROVE": "APPROVED", "EDIT_AND_APPROVE": "EDITED", "REJECT": "REJECTED"}
ONCE_PER_ORDER = ("issue_refund", "send_replacement")
LEASE_SECONDS = float(os.getenv("STUCK_AFTER_SECONDS", "120"))
log = logging.getLogger("langgate.execution")
router = APIRouter(prefix="/api/v1/requests", tags=["Execution"])


def max_attempts() -> int:
    return int(os.getenv("EXEC_MAX_ATTEMPTS") or 5)


def retry_delay(attempts: int) -> float:
    """30s, 60s, 120s and so on, never more than an hour."""
    base = float(os.getenv("EXEC_RETRY_SECONDS") or 30)
    return min(base * 2 ** (attempts - 1), 3600)


class Unconfirmed(Exception):
    def __init__(self, message: str, status: str):
        super().__init__(message)
        self.status = status  # FAILED or UNKNOWN


def execution_status(row: HITLRequest, decision: str, status: str,
                     source: str | None = None) -> str:
    """Has the action happened? Kept apart from whether it was approved."""
    if decision == "REJECT":
        return "NOT_RUN"
    if status in ("FAILED", "UNKNOWN"):
        return status
    if source == "admin":  # checked by a person, so an agent must not do it again
        return "DONE"
    if row.workflow_name == "external_action_v1":
        return "WAITING_FOR_AGENT"
    return "SIMULATED" if source == "simulated" else "DONE"


def attempt_outcome(status: str, source: str | None, nothing_sent: bool) -> str:
    """One try, as it is listed. A simulated one did nothing; a given-up one is not a mystery."""
    if status == "FAILED":
        return "NOT_DONE"
    if status == "UNKNOWN":
        return "EXHAUSTED" if nothing_sent else "UNKNOWN"
    return "SIMULATED" if source == "simulated" else "DONE"


def evidence(values: dict) -> str | None:
    """What a finished workflow says about its own action."""
    return values.get("outcome_source")


def retry_info(row: HITLRequest, has_job: bool) -> dict:
    """Who may try this again, and why. "by" is admin, automatic, agent or none."""
    done = row.execution_status
    if done == "RETRY_SCHEDULED":
        return {"by": "automatic", "reason": "Nothing was sent. LangGate will try again."}
    if row.status == "UNKNOWN":
        if not has_job:
            return {"by": "none", "reason": "Check the service, then mark it done or not done."}
        if done == "DEAD_LETTER":
            return {"by": "admin", "reason": "Nothing was sent, so trying again is safe."}
        return {"by": "admin", "reason": "It may already have run. Try again only if your service "
                                         "ignores a repeated Idempotency-Key."}
    if done == "WAITING_FOR_AGENT":
        return {"by": "agent", "reason": "The agent carries it out once and reports the result."}
    if done == "FAILED":
        return {"by": "none", "reason": "Send it as a new request."}
    if done == "SIMULATED":
        return {"by": "none", "reason": "Nothing was sent. Set ACTION_URL to carry actions out."}
    return {"by": "none", "reason": ""}


def repeats_allowed() -> bool:
    return os.getenv("ALLOW_REPEAT_ACTIONS", "").strip().lower() == "true"


async def take(sessions, request_id: str) -> ExecutionJob | None:
    """Lease the job, so only one server works on it."""
    now = time.time()
    async with sessions() as db:
        result = await db.execute(
            update(ExecutionJob)
            .where(ExecutionJob.request_id == request_id, ExecutionJob.lease_until <= now,
                   or_(ExecutionJob.next_try.is_(None), ExecutionJob.next_try <= now))
            .values(lease_until=now + LEASE_SECONDS, attempts=ExecutionJob.attempts + 1,
                    next_try=None))
        await db.commit()
        if result.rowcount != 1:
            return None
        return await db.get(ExecutionJob, request_id)


async def renew(sessions, job: ExecutionJob) -> bool:
    """Extend the lease. False once someone else has taken the job over.

    "attempts" goes up every time the job is taken, so it tells holders apart.
    """
    async with sessions() as db:
        result = await db.execute(
            update(ExecutionJob)
            .where(ExecutionJob.request_id == job.request_id,
                   ExecutionJob.attempts == job.attempts)
            .values(lease_until=time.time() + LEASE_SECONDS))
        await db.commit()
    return result.rowcount == 1


async def heartbeat(sessions, job: ExecutionJob):
    while True:
        await asyncio.sleep(LEASE_SECONDS / 3)
        try:
            if not await renew(sessions, job):
                return
        except Exception:  # a short database problem; try again next time
            log.warning("Could not renew the lease on %s", job.request_id)


async def settle(state, row: HITLRequest, job: ExecutionJob, status: str, *,
                 event: str, actor: str, note: str | None = None, after: dict | None = None,
                 expected: tuple = ("RESUMING",), nothing_sent: bool = False,
                 source: str | None = None):
    """Save the outcome, its audit record and the clean-up together."""
    async with audit.transaction(state.sessions) as db:
        if expected == ("RESUMING",):  # a worker reporting: it must still hold the job
            held = await db.execute(
                update(ExecutionJob)
                .where(ExecutionJob.request_id == row.id, ExecutionJob.attempts == job.attempts)
                .values(lease_until=ExecutionJob.lease_until))
            if held.rowcount != 1:
                log.warning("Result for %s ignored: another server took the job over", row.id)
                return False
        result = await db.execute(
            update(HITLRequest)
            .where(HITLRequest.id == row.id, HITLRequest.status.in_(expected))
            .values(status=status,
                    execution_status=("DEAD_LETTER" if status == "UNKNOWN" and nothing_sent
                                      else execution_status(row, job.decision, status, source)),
                    outcome_source=None if source == "simulated" else source,
                    final_args=None if job.decision == "REJECT" else job.final_args,
                    decided_by=job.reviewer, decision_reason=job.reason, decided_at=now_iso()))
        if result.rowcount != 1:
            return False
        # Close the attempt, including one left open by a server that stopped.
        await db.execute(
            update(ExecutionAttempt)
            .where(ExecutionAttempt.request_id == row.id, ExecutionAttempt.finished_at.is_(None))
            .values(finished_at=now_iso(), note=note or "",
                    outcome=attempt_outcome(status, source, nothing_sent)))
        if status == "UNKNOWN" and not nothing_sent:
            await db.execute(update(ExecutionJob).where(ExecutionJob.request_id == row.id)
                             .values(uncertain=True))
        if status != "UNKNOWN":  # an unknown one keeps its job, so it can be retried
            await db.execute(delete(ExecutionJob).where(ExecutionJob.request_id == row.id))
        if status == "FAILED":  # nothing happened, so the order is free again
            await db.execute(delete(OrderLock).where(OrderLock.request_id == row.id))
        await audit.add(db, request_id=row.id, thread_id=row.thread_id, event_type=event,
                        actor_id=actor, reason=note, after_state=after)
        await db.commit()
    await events.publish(state.broker, "REQUEST_UPDATED", row.id)
    if status == "UNKNOWN":
        await notify.alert(state.sessions, "OUTCOME_UNKNOWN", row)
    return True


async def schedule_retry(state, row: HITLRequest, job: ExecutionJob, note: str) -> float | None:
    """Put a job that sent nothing back in the queue. Returns the wait, or None if taken over."""
    wait = retry_delay(job.attempts)
    async with audit.transaction(state.sessions) as db:
        held = await db.execute(
            update(ExecutionJob)
            .where(ExecutionJob.request_id == row.id, ExecutionJob.attempts == job.attempts)
            .values(lease_until=0, next_try=time.time() + wait))
        if held.rowcount != 1:
            return None
        await db.execute(update(HITLRequest).where(HITLRequest.id == row.id)
                         .values(execution_status="RETRY_SCHEDULED"))
        await db.execute(
            update(ExecutionAttempt)
            .where(ExecutionAttempt.request_id == row.id, ExecutionAttempt.finished_at.is_(None))
            .values(finished_at=now_iso(), outcome="NOT_DONE", note=note))
        await audit.add(db, request_id=row.id, thread_id=row.thread_id,
                        event_type="RETRY_SCHEDULED", actor_id="SYSTEM", reason=note)
        await db.commit()
    await events.publish(state.broker, "REQUEST_UPDATED", row.id)
    return wait


async def retry_due(state):
    """Run the retries whose time has come. Held back while the emergency stop is on."""
    now = time.time()
    async with state.sessions() as db:
        with tenant.system():
            due = (await db.execute(select(ExecutionJob.org_id, ExecutionJob.request_id).where(
                ExecutionJob.next_try <= now, ExecutionJob.lease_until <= now))).all()
    for org_id, request_id in due:
        with tenant.use(org_id):  # each organization has its own emergency stop
            if await stop.active(state.sessions):
                continue
            try:
                await run(state, request_id)
            except Unconfirmed:
                pass  # already saved: scheduled again, or waiting for a person
            except Exception:
                log.exception("Retry of %s failed", request_id)


async def reconcile(state):
    """Settle unknown outcomes that the payment or shipping service can confirm."""
    if not actions.status_check_enabled():
        return
    async with state.sessions() as db:
        with tenant.system():
            pairs = (await db.execute(
                select(HITLRequest, ExecutionJob)
                .join(ExecutionJob, ExecutionJob.request_id == HITLRequest.id)
                .where(HITLRequest.status == "UNKNOWN",
                       HITLRequest.workflow_name != "external_action_v1")
                .order_by(func.random()).limit(20))).all()  # so none is starved by the others
    for row, job in pairs:
        reference = await asyncio.to_thread(actions.lookup, f"{row.thread_id}:{row.tool_name}")
        if reference:
            with tenant.use(row.org_id):
                await settle(state, row, job, EVENTS[job.decision], event="RECONCILED",
                             actor="SYSTEM", note=f"The service confirmed it (reference {reference})",
                             expected=("UNKNOWN",), source="service")


def as_approved(row: HITLRequest, snapshot) -> bool:
    """Is the workflow still waiting at exactly the point, with exactly the action, that was shown
    to the reviewer? The saved workflow state is separate from our tables, so both are checked."""
    if not snapshot.next or snapshot.config["configurable"].get("checkpoint_id") != row.checkpoint_id:
        return False
    waiting = [i.value for task in snapshot.tasks for i in task.interrupts]
    return (len(waiting) == 1 and waiting[0].get("tool_name") == row.tool_name
            and waiting[0].get("proposed_args") == row.proposed_args)


async def run(state, request_id: str) -> dict | None:
    """Resume the workflow for a job. Returns its output, or None if another server has it."""
    job = await take(state.sessions, request_id)
    if not job:
        return None
    async with state.sessions() as db:
        row = await db.get(HITLRequest, request_id)
    config = {"configurable": {"thread_id": row.thread_id}}
    if job.decision != "REJECT":
        # Checked at the last moment: the stop may have gone on after the approval.
        if await stop.active(state.sessions):
            status = "FAILED" if job.attempts == 1 else "UNKNOWN"  # an earlier try may have run
            message = "Emergency stop is on, so this was not run."
            await settle(state, row, job, status, event=status, actor="SYSTEM", note=message)
            raise Unconfirmed(message, status)
        snapshot = await state.graph.aget_state(config)
        if not as_approved(row, snapshot):
            # Nothing is sent from a state the reviewer did not see.
            untouched = job.attempts == 1 and snapshot.next
            status = "FAILED" if untouched else "UNKNOWN"
            message = "The workflow no longer matches what was approved, so this was not run."
            log.error("Checkpoint mismatch for %s", row.id)
            await settle(state, row, job, status, event="CHECKPOINT_MISMATCH", actor="SYSTEM",
                         note=message)
            raise Unconfirmed(message, status)
        if row.workflow_name != "external_action_v1":  # an agent's own try is recorded when reported
            async with state.sessions() as db:
                db.add(ExecutionAttempt(request_id=row.id))
                await db.commit()
    beat = asyncio.create_task(heartbeat(state.sessions, job))
    try:
        with telemetry.span("workflow.resume", row.thread_id, request_id=row.id,
                            checkpoint_id=row.checkpoint_id, action=job.decision,
                            user=job.reviewer,
                            waited_seconds=telemetry.seconds_since(row.created_at, now_iso())):
            output = await state.graph.ainvoke(
                Command(resume={"action": job.decision, "final_args": job.final_args,
                                "reviewer_id": job.reviewer, "reason": job.reason,
                                "decided_at": now_iso()}), config)
    except Exception as exc:
        known = isinstance(exc, actions.ActionError)
        nothing_ran = isinstance(exc, actions.ActionRefused) or job.decision == "REJECT"
        status = "FAILED" if nothing_ran else "UNKNOWN"
        # Nothing was sent, and no earlier try could have been: safe to deal with automatically.
        unsent = (isinstance(exc, actions.ActionUnreachable) and not job.uncertain
                  and job.decision != "REJECT")
        if unsent and job.attempts < max_attempts():
            wait = await schedule_retry(state, row, job, str(exc))
            if wait is not None:
                raise Unconfirmed(f"{exc} LangGate will try again in {int(wait)} seconds.", "QUEUED")
        message = str(exc) if known else (
            "The workflow stopped unexpectedly. Check whether the action ran.")
        if not known:
            log.exception("Execution of %s failed", row.id)
        if unsent:  # the dead-letter queue: kept, with its job, until an admin decides
            message = f"{exc} Gave up after {job.attempts} tries."
        await settle(state, row, job, status, event="DEAD_LETTER" if unsent else status,
                     actor="SYSTEM", note=message, nothing_sent=unsent,
                     source="service" if isinstance(exc, actions.ActionRefused) else None)
        raise Unconfirmed(message, status if known else "ERROR")
    finally:
        beat.cancel()
    await settle(state, row, job, EVENTS[job.decision], event="RESUMED", actor=job.reviewer,
                 after={"workflow_status": output["status"]}, source=evidence(output))
    return output


async def recover_job(state, row: HITLRequest, job: ExecutionJob):
    """For a job whose server stopped."""
    if job.next_try is not None:  # waiting for its next try, which retry_due handles
        return
    if job.attempts == 0:  # never started, so nothing can have run
        try:
            await run(state, row.id)
        except Unconfirmed:
            pass  # already saved as FAILED or UNKNOWN
        return
    job = await take(state.sessions, row.id)
    if not job:
        return
    snapshot = await state.graph.aget_state({"configurable": {"thread_id": row.thread_id}})
    if not snapshot.next:  # the workflow finished; only our update was lost
        await settle(state, row, job, EVENTS[job.decision], event="RECOVERED", actor="SYSTEM",
                     note="Workflow had finished; status restored",
                     source=evidence(snapshot.values))
    else:
        await settle(state, row, job, "UNKNOWN", event="UNKNOWN", actor="SYSTEM",
                     note="The server stopped while carrying this out. Check whether it ran.")


class Resolution(BaseModel):
    outcome: str = Field(pattern="^(DONE|NOT_DONE|RETRY)$")
    reason: str = Field(min_length=1, max_length=500)
    reference: str = Field(default="", max_length=128)


@router.post("/{request_id}/resolve")
async def resolve(request_id: str, body: Resolution, request: Request,
                  admin: str = Depends(require("ADMIN"))):
    """For an UNKNOWN request, after checking the payment or shipping service."""
    state = request.app.state
    if body.outcome == "RETRY" and await stop.active(state.sessions):
        raise HTTPException(409, stop.MESSAGE)
    async with state.sessions() as db:
        row = await db.get(HITLRequest, request_id)
        job = await db.get(ExecutionJob, request_id)
    if not row:
        raise HTTPException(404, "Request not found")
    # A scheduled retry can be called off, for example during an emergency stop.
    waiting = (row.status == "RESUMING" and job is not None and job.next_try is not None
               and body.outcome == "NOT_DONE")
    if row.status != "UNKNOWN" and not waiting:
        raise HTTPException(409, "Only a request with an unknown outcome can be resolved")
    reason = body.reason.strip()
    if not reason:
        raise HTTPException(422, "A reason is required")
    if body.outcome == "DONE" and not body.reference.strip():
        raise HTTPException(422, "Enter the transaction reference you found")

    if body.outcome == "RETRY":
        if not job:
            raise HTTPException(409, "This one cannot be retried. Mark it done or not done.")
        async with audit.transaction(state.sessions) as db:
            result = await db.execute(
                update(HITLRequest)
                .where(HITLRequest.id == row.id, HITLRequest.status == "UNKNOWN")
                .values(status="RESUMING", execution_status="RUNNING"))
            if result.rowcount != 1:
                raise HTTPException(409, "Someone else is resolving this")
            await db.execute(update(ExecutionJob).where(ExecutionJob.request_id == row.id)
                             .values(lease_until=0))
            await audit.add(db, request_id=row.id, thread_id=row.thread_id,
                            event_type="RETRIED", actor_id=admin, reason=reason)
            await db.commit()
        try:
            await run(state, row.id)  # the same Idempotency-Key as the first try
        except Unconfirmed as exc:
            raise HTTPException(502, str(exc))
    else:
        done = body.outcome == "DONE"
        decision = job.decision if job else "APPROVE"
        stand_in = job or ExecutionJob(decision=decision, final_args=row.final_args,
                                       reviewer=row.decided_by, reason=row.decision_reason or "")
        note = f"{reason} (reference {body.reference.strip()})" if done else reason
        saved = await settle(state, row, stand_in, EVENTS[decision] if done else "FAILED",
                             event="CONFIRMED_DONE" if done else "CONFIRMED_NOT_DONE",
                             actor=admin, note=note, source="admin",
                             expected=("RESUMING",) if waiting else ("UNKNOWN",))
        if not saved:
            raise HTTPException(409, "Someone else is resolving this")
    async with state.sessions() as db:
        row = await db.get(HITLRequest, request_id)
    return {"request_id": row.id, "status": row.status}


@router.get("/{request_id}/attempts")
async def attempts(request_id: str, request: Request,
                   user: str = Depends(require("OPERATOR", "APPROVER", "ADMIN", "AUDITOR"))):
    """Every try at carrying this out, oldest first."""
    async with request.app.state.sessions() as db:
        rows = await db.scalars(select(ExecutionAttempt)
                                .where(ExecutionAttempt.request_id == request_id)
                                .order_by(ExecutionAttempt.id))
        return [{"number": number, "started_at": a.started_at, "finished_at": a.finished_at,
                 "outcome": a.outcome, "note": a.note} for number, a in enumerate(rows, 1)]
