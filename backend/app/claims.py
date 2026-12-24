"""Claiming: a reviewer reserves a pending request for a few minutes."""
import os
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import delete, exists, select, update
from sqlalchemy.exc import IntegrityError

from . import audit, events
from .auth import require
from .db import Claim, HITLRequest

router = APIRouter(prefix="/api/v1/requests", tags=["Claims"])


def held_by_someone_else(request_id: str, user: str):
    """SQL condition, so the decision's own UPDATE can respect claims atomically."""
    return exists().where(Claim.request_id == request_id, Claim.claimed_by != user,
                          Claim.expires_at > time.time())


async def pending_request(db, request_id: str) -> HITLRequest:
    row = await db.get(HITLRequest, request_id)
    if not row:
        raise HTTPException(404, "Request not found")
    if row.status != "PENDING":
        raise HTTPException(409, "This request is no longer pending")
    return row


@router.post("/{request_id}/claim")
async def claim(request_id: str, request: Request,
                user: str = Depends(require("APPROVER", "ADMIN"))):
    state = request.app.state
    expires = time.time() + int(os.getenv("CLAIM_SECONDS", "300"))
    async with state.sessions() as db:
        row = await pending_request(db, request_id)
        # Take over only our own claim or an expired one.
        taken = await db.execute(
            update(Claim)
            .where(Claim.request_id == request_id,
                   (Claim.claimed_by == user) | (Claim.expires_at <= time.time()))
            .values(claimed_by=user, expires_at=expires))
        if taken.rowcount == 0:
            db.add(Claim(request_id=request_id, claimed_by=user, expires_at=expires))
        try:
            await db.commit()
        except IntegrityError:  # the primary key allows one claim per request
            raise HTTPException(409, "Someone else has claimed this request")
    await audit.append(state.sessions, request_id=request_id, thread_id=row.thread_id,
                       event_type="CLAIMED", actor_id=user)
    await events.publish(state.broker, "REQUEST_UPDATED", request_id)
    return {"claimed_by": user, "claim_expires_at": expires}


@router.post("/{request_id}/release", status_code=204)
async def release(request_id: str, request: Request,
                  user: str = Depends(require("APPROVER", "ADMIN"))):
    state = request.app.state
    async with state.sessions() as db:
        row = await pending_request(db, request_id)
        current = await db.scalar(select(Claim).where(Claim.request_id == request_id))
        if not current:
            return
        is_admin = request.state.role == "ADMIN"
        if current.claimed_by != user and not is_admin:
            raise HTTPException(403, "Only the claimer or an admin can release it")
        await db.execute(delete(Claim).where(Claim.request_id == request_id))
        await db.commit()
    await audit.append(state.sessions, request_id=request_id, thread_id=row.thread_id,
                       event_type="RELEASED", actor_id=user)
    await events.publish(state.broker, "REQUEST_UPDATED", request_id)
