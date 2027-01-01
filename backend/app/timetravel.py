"""Checkpoint history, and reopening a request from an earlier checkpoint.

Only REJECTED or EXPIRED requests can be reopened: their tool never ran, so
reopening cannot repeat an action. The new request needs approval again.
"""
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from . import guardrails, policies, submissions, telemetry
from .auth import require
from .db import AgentKey, Claim, HITLRequest

REOPENABLE = ("REJECTED", "EXPIRED")
LOCK_SECONDS = 120  # frees the lock if the server dies part way
router = APIRouter(prefix="/api/v1/threads", tags=["Time travel"])


class Rewind(BaseModel):
    checkpoint_id: str
    reason: str = Field(min_length=1)
    proposed_amount: float | None = Field(default=None, gt=0, le=50000)

    @field_validator("proposed_amount")
    @classmethod
    def whole_paise(cls, value):
        if value is not None and not guardrails.whole_paise(value):
            raise ValueError("at most 2 decimal places")
        return value


async def latest_request(state, thread_id: str) -> HITLRequest:
    async with state.sessions() as db:
        row = await db.scalar(select(HITLRequest).where(HITLRequest.thread_id == thread_id)
                              .order_by(HITLRequest.created_at.desc()).limit(1))
    if not row:
        raise HTTPException(404, "Thread not found")
    return row


async def snapshots(state, thread_id: str) -> list:
    config = {"configurable": {"thread_id": thread_id}}
    return [s async for s in state.graph.aget_state_history(config)]  # newest first


@router.get("/{thread_id}/history")
async def history(thread_id: str, request: Request,
                  user: str = Depends(require("APPROVER", "ADMIN", "AUDITOR"))):
    state = request.app.state
    row = await latest_request(state, thread_id)
    return [{"checkpoint_id": s.config["configurable"]["checkpoint_id"],
             "created_at": s.created_at,
             "next": list(s.next),
             "values": s.values,
             "rewindable": row.status in REOPENABLE and row.node_name in s.next}
            for s in await snapshots(state, thread_id)]


@router.post("/{thread_id}/rewind", status_code=201)
async def rewind(thread_id: str, body: Rewind, request: Request,
                 user: str = Depends(require("ADMIN"))):
    state = request.app.state
    old = await latest_request(state, thread_id)
    if old.status not in REOPENABLE:
        raise HTTPException(409, "Only rejected or expired requests can be reopened")
    if not body.reason.strip():
        raise HTTPException(422, "A reason is required")
    if body.proposed_amount is not None and old.tool_name != "issue_refund":
        raise HTTPException(422, "Only a refund has an amount")
    target = next((s for s in await snapshots(state, thread_id)
                   if s.config["configurable"]["checkpoint_id"] == body.checkpoint_id
                   and old.node_name in s.next), None)
    if not target:
        raise HTTPException(400, "Pick a checkpoint taken just before the approval step")

    # One reopening at a time: the claims table allows one row per request.
    async with state.sessions() as db:
        await db.execute(delete(Claim).where(Claim.request_id == old.id,
                                             Claim.expires_at <= time.time()))
        db.add(Claim(request_id=old.id, claimed_by=user, expires_at=time.time() + LOCK_SECONDS))
        try:
            await db.commit()
        except IntegrityError:
            raise HTTPException(409, "Someone else is already reopening this request")
    try:
        # Another admin may have finished reopening while we were reading.
        if (await latest_request(state, thread_id)).id != old.id:
            raise HTTPException(409, "This request has already been reopened")

        patch = {"status": "AWAITING_APPROVAL", "result_message": ""}
        if body.proposed_amount is not None:
            patch["proposed_amount"] = body.proposed_amount
        # Forking adds a new branch; the original checkpoints are kept.
        with telemetry.span("workflow.rewind", thread_id, user=user):
            fork = await state.graph.aupdate_state(target.config, patch, as_node="propose_refund")
            await state.graph.ainvoke(None, fork)

        snapshot = await state.graph.aget_state({"configurable": {"thread_id": thread_id}})
        payload = snapshot.tasks[0].interrupts[0].value
        payload.pop("gate_version")
        row = HITLRequest(thread_id=thread_id,
                          checkpoint_id=snapshot.config["configurable"]["checkpoint_id"], created_by=user, **payload)
        if row.workflow_name == "external_action_v1":
            # Never below what it was, nor below what the admin requires today.
            async with state.sessions() as db:
                floor = await db.scalar(select(AgentKey.min_risk).where(
                    AgentKey.name == row.context_snapshot["agent"]))
            row.risk_level = submissions.highest(row.risk_level, old.risk_level,
                                                 floor or old.risk_level)
        row.assigned_role = guardrails.assigned_role(
            await policies.load(state.sessions), row.tool_name, row.proposed_args)
        await submissions.save(
            state, row, event_type="REWOUND", actor=user, reason=body.reason,
            before={"checkpoint_id": body.checkpoint_id, "request_id": old.id})
    finally:
        async with state.sessions() as db:
            await db.execute(delete(Claim).where(Claim.request_id == old.id))
            await db.commit()

    return {"request_id": row.id, "status": row.status}
