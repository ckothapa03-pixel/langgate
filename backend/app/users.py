"""User management, for admins only. Changes are written to the audit log."""
import asyncio
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from . import audit
from .auth import password_fields, require
from .db import Account

router = APIRouter(prefix="/api/v1/users", tags=["Users"])
Role = Literal["OPERATOR", "APPROVER", "ADMIN", "AUDITOR"]


class NewUser(BaseModel):
    username: str = Field(pattern=r"^[a-z0-9_.-]{3,32}$")
    password: str = Field(min_length=8, max_length=128)
    role: Role


class Changes(BaseModel):
    role: Role | None = None
    active: bool | None = None
    password: str | None = Field(default=None, min_length=8, max_length=128)


def public(row: Account) -> dict:
    return {"username": row.username, "role": row.role, "active": row.active}


async def record(request: Request, event: str, actor: str, username: str, after: dict):
    await audit.append(request.app.state.sessions, request_id=username, thread_id="users",
                       event_type=event, actor_id=actor, after_state=after)


@router.get("")
async def list_users(request: Request, admin: str = Depends(require("ADMIN"))):
    async with request.app.state.sessions() as db:
        return [public(r) for r in await db.scalars(select(Account).order_by(Account.username))]


@router.post("", status_code=201)
async def create_user(body: NewUser, request: Request, admin: str = Depends(require("ADMIN"))):
    fields = await asyncio.to_thread(password_fields, body.password)
    row = Account(username=body.username, role=body.role, active=True, **fields)
    async with request.app.state.sessions() as db:
        db.add(row)
        try:
            await db.commit()
        except IntegrityError:
            raise HTTPException(409, "That username is already taken")
    await record(request, "USER_CREATED", admin, row.username, public(row))
    return public(row)


@router.patch("/{username}")
async def update_user(username: str, body: Changes, request: Request,
                      admin: str = Depends(require("ADMIN"))):
    # Stops an admin locking everyone out, themselves included.
    if username == admin and (body.role not in (None, "ADMIN") or body.active is False):
        raise HTTPException(409, "You cannot remove your own admin access")
    fields = (await asyncio.to_thread(password_fields, body.password)) if body.password else {}
    async with request.app.state.sessions() as db:
        row = await db.get(Account, username)
        if not row:
            raise HTTPException(404, "User not found")
        if body.role:
            row.role = body.role
        if body.active is not None:
            row.active = body.active
        for name, value in fields.items():
            setattr(row, name, value)
        if body.password or body.active is False:
            row.session_version += 1
        await db.commit()
    changed = {**public(row), "password_reset": bool(body.password)}
    await record(request, "USER_UPDATED", admin, username, changed)
    return public(row)
