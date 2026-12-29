"""The emergency stop: while it is on, nothing is approved and nothing is run.

It cannot recall a call already on its way to a payment or shipping service, or values
an agent has already collected.
"""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from . import audit, events, tenant
from .auth import require
from .db import SystemFlag, now_iso

NAME = "emergency_stop"
MESSAGE = "Emergency stop is on. Nothing can be approved or run until an admin turns it off."
router = APIRouter(prefix="/api/v1/emergency-stop", tags=["Emergency stop"])


async def active(sessions) -> bool:
    async with sessions() as db:
        flag = await db.get(SystemFlag, (tenant.org(), NAME))
    return bool(flag and flag.enabled)


def describe(flag: SystemFlag | None) -> dict:
    if not flag:
        return {"enabled": False, "changed_by": None, "changed_at": None, "reason": ""}
    return {"enabled": flag.enabled, "changed_by": flag.changed_by,
            "changed_at": flag.changed_at, "reason": flag.reason}


@router.get("")
async def read(request: Request,
               user: str = Depends(require("OPERATOR", "APPROVER", "ADMIN", "AUDITOR"))):
    async with request.app.state.sessions() as db:
        return describe(await db.get(SystemFlag, (tenant.org(), NAME)))


class Switch(BaseModel):
    enabled: bool
    reason: str = Field(min_length=1, max_length=500)


@router.post("")
async def switch(body: Switch, request: Request, admin: str = Depends(require("ADMIN"))):
    reason = body.reason.strip()
    if not reason:
        raise HTTPException(422, "A reason is required")
    async with audit.transaction(request.app.state.sessions) as db:
        flag = await db.get(SystemFlag, (tenant.org(), NAME))
        if not flag:
            flag = SystemFlag(name=NAME)
            db.add(flag)
        flag.enabled, flag.changed_by, flag.changed_at, flag.reason = (
            body.enabled, admin, now_iso(), reason)
        await audit.add(db, request_id="system", thread_id="system",
                        event_type="STOP_ON" if body.enabled else "STOP_OFF",
                        actor_id=admin, reason=reason)
        await db.commit()
    await events.publish(request.app.state.broker, "SYSTEM_CHANGED", "system")
    return describe(flag)
