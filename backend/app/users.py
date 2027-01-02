"""User management for admins, and changing your own password. Changes are written to the audit log."""
import asyncio
import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from . import tenant
from . import audit, mfa, secretbox, settings
from .auth import (MAX_SESSION_SECONDS, REFRESH_SECONDS, begin, clear_attempts, count_attempt,
                   password_fields, password_matches, require, user_of)
from .db import Account, RevokedSession, SessionToken

router = APIRouter(prefix="/api/v1/users", tags=["Users"])
Role = Literal["OPERATOR", "APPROVER", "FINANCE_APPROVER", "ADMIN", "AUDITOR"]
ROLES = ("OPERATOR", "APPROVER", "ADMIN", "AUDITOR")  # FINANCE_APPROVER counts as APPROVER


class NewUser(BaseModel):
    username: str = Field(pattern=r"^[a-z0-9_.+@-]{3,128}$")
    password: str = Field(min_length=8, max_length=128)
    role: Role


class Changes(BaseModel):
    role: Role | None = None
    active: bool | None = None
    password: str | None = Field(default=None, min_length=8, max_length=128)
    reset_mfa: bool = False  # for someone who lost their phone
    reset_sso: bool = False  # the person's account at the provider was replaced


class PasswordChange(BaseModel):
    current_password: str = Field(max_length=128)
    new_password: str = Field(min_length=12, max_length=128)


def check_strength(password: str | None):
    if password and settings.production() and (
            len(password) < settings.MIN_PASSWORD or password == settings.PUBLIC_PASSWORD):
        raise HTTPException(422, f"Use at least {settings.MIN_PASSWORD} characters")


def public(row: Account) -> dict:
    return {"username": row.username, "full_name": row.full_name, "role": row.role,
            "active": row.active,
            "mfa": bool(row.totp_on),
            "sso_linked": bool(row.sso_subject)}


async def record(request: Request, event: str, actor: str, username: str, after: dict):
    await audit.append(request.app.state.sessions, request_id=username, thread_id="users",
                       event_type=event, actor_id=actor, after_state=after)


@router.get("/password-rules")
async def password_rules(admin: str = Depends(require("ADMIN"))):
    """What the Team screen must ask for, so its hints match what the server accepts."""
    return {"min_length": settings.MIN_PASSWORD if settings.production() else 8,
            "email_required": not tenant.is_default()}


@router.get("")
async def list_users(request: Request, admin: str = Depends(require("ADMIN"))):
    async with request.app.state.sessions() as db:
        return [public(r) for r in await db.scalars(select(Account).order_by(Account.username))]


@router.post("", status_code=201)
async def create_user(body: NewUser, request: Request, admin: str = Depends(require("ADMIN"))):
    check_strength(body.password)
    if not tenant.is_default() and "@" not in body.username:
        raise HTTPException(422, "Use the person's email address as the username")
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


class Profile(BaseModel):
    full_name: str = Field(min_length=1, max_length=120)


@router.get("/me")
async def my_profile(request: Request, user: str = Depends(require(*ROLES, before_mfa=True))):
    async with request.app.state.sessions() as db:
        return public(await db.get(Account, user))


@router.patch("/me")
async def update_profile(body: Profile, request: Request,
                         user: str = Depends(require(*ROLES, before_mfa=True))):
    name = body.full_name.strip()
    if not name:
        raise HTTPException(422, "Enter your name")
    async with request.app.state.sessions() as db:
        row = await db.get(Account, user)
        row.full_name = name
        await db.commit()
    await record(request, "PROFILE_UPDATED", user, user, {"full_name": name})
    return public(row)


async def live_sessions(request: Request, user: str) -> list[SessionToken]:
    now = time.time()
    async with request.app.state.sessions() as db:
        account = await db.get(Account, user)
        ended = select(RevokedSession.sid)
        return list(await db.scalars(select(SessionToken).where(
            SessionToken.username == user, SessionToken.version == account.session_version,
            SessionToken.expires_at > now, SessionToken.rotated_at > now - REFRESH_SECONDS,
            SessionToken.sid.not_in(ended)).order_by(SessionToken.rotated_at.desc())))


@router.get("/me/sessions")
async def my_sessions(request: Request, user: str = Depends(require(*ROLES))):
    return [{"id": s.sid, "device": s.device, "ip": s.ip, "created_at": s.created_at,
             "last_seen": s.rotated_at, "current": s.sid == request.state.sid}
            for s in await live_sessions(request, user)]


@router.delete("/me/sessions/{sid}", status_code=204)
async def end_session(sid: str, request: Request, user: str = Depends(require(*ROLES))):
    if sid not in {s.sid for s in await live_sessions(request, user)}:  # only your own
        raise HTTPException(404, "Session not found")
    async with request.app.state.sessions() as db:
        await db.execute(delete(RevokedSession).where(RevokedSession.expires_at < time.time()))
        await db.merge(RevokedSession(sid=sid, expires_at=time.time() + MAX_SESSION_SECONDS))
        await db.commit()
    await record(request, "SESSION_ENDED", user, user, {"username": user})


@router.patch("/{username}")
async def update_user(username: str, body: Changes, request: Request,
                      admin: str = Depends(require("ADMIN"))):
    # Stops an admin locking everyone out, themselves included.
    if username == admin and (body.role not in (None, "ADMIN") or body.active is False):
        raise HTTPException(409, "You cannot remove your own admin access")
    check_strength(body.password)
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
        if body.reset_mfa:
            row.totp_on, row.totp_secret, row.recovery_codes, row.totp_last_step = False, None, None, None
        if body.reset_sso:
            row.sso_subject = None
        if body.password or body.reset_mfa or body.reset_sso or body.active is False:
            row.session_version += 1
        await db.commit()
    changed = {**public(row), "password_reset": bool(body.password), "mfa_reset": body.reset_mfa,
               "sso_reset": body.reset_sso}
    await record(request, "USER_UPDATED", admin, username, changed)
    return public(row)


@router.post("/me/password")
async def change_own_password(body: PasswordChange, request: Request, response: Response,
                              user: str = Depends(require(*ROLES, before_mfa=True))):
    """Signs out every other session of this user; this one gets fresh tokens."""
    key = (user, "password-change")
    count_attempt(key)  # a stolen access token must not allow endless guessing
    async with request.app.state.sessions() as db:
        row = await db.get(Account, user)
        if not await asyncio.to_thread(password_matches, body.current_password, row):
            raise HTTPException(403, "The current password is wrong")
        if body.new_password in (body.current_password, "langgate-dev"):
            raise HTTPException(422, "Choose a different password")
        for name, value in (await asyncio.to_thread(password_fields, body.new_password)).items():
            setattr(row, name, value)
        row.session_version += 1
        await db.commit()
    await record(request, "PASSWORD_CHANGED", user, user, {"username": user})
    return await begin(request, response, user_of(row), row.session_version)


class Proof(BaseModel):
    password: str = Field(max_length=128)


class Code(BaseModel):
    code: str = Field(max_length=32)


class Removal(Proof):
    code: str = Field(max_length=32)  # from the app, or a recovery code


async def own_account(request: Request, user: str, password: str) -> Account:
    count_attempt((user, "mfa"))
    async with request.app.state.sessions() as db:
        row = await db.get(Account, user)
    if not await asyncio.to_thread(password_matches, password, row):
        raise HTTPException(403, "The password is wrong")
    clear_attempts((user, "mfa"))  # only wrong tries should add up
    return row


@router.post("/me/mfa/setup")
async def mfa_setup(body: Proof, request: Request,
                    user: str = Depends(require(*ROLES, before_mfa=True))):
    """Step 1: get a key for the authenticator app. Nothing changes until it is confirmed."""
    row = await own_account(request, user, body.password)
    if row.totp_on:
        raise HTTPException(409, "Two-step login is already on")
    secret = mfa.new_secret()
    async with request.app.state.sessions() as db:
        (await db.get(Account, user)).totp_secret = secretbox.encrypt(secret)
        await db.commit()
    return {"secret": secret, "url": mfa.otpauth_url(user, secret)}


@router.post("/me/mfa/enable")
async def mfa_enable(body: Code, request: Request, response: Response,
                     user: str = Depends(require(*ROLES, before_mfa=True))):
    """Step 2: prove the app works. Other sessions of this user are signed out."""
    count_attempt((user, "mfa-code"))
    async with request.app.state.sessions() as db:
        row = await db.get(Account, user)
        if row.totp_on or not row.totp_secret:
            raise HTTPException(409, "Start the set-up again")
        secret = secretbox.decrypt(row.totp_secret)
        if not secret:
            raise HTTPException(409, "Start the set-up again")
        step = mfa.matching_step(secret, mfa.clean(body.code))
        if step is None:
            raise HTTPException(422, "That code is wrong. Check the time on your phone.")
        codes = mfa.new_recovery_codes()
        row.totp_on, row.totp_last_step = True, step
        row.recovery_codes = ",".join(mfa.hashed(c) for c in codes)
        row.session_version += 1
        await db.commit()
    clear_attempts((user, "mfa-code"))
    await record(request, "MFA_ENABLED", user, user, {"username": user})
    return {**await begin(request, response, user_of(row), row.session_version),
            "recovery_codes": codes}


@router.post("/me/mfa/disable")
async def mfa_disable(body: Removal, request: Request, response: Response,
                      user: str = Depends(require(*ROLES, before_mfa=True))):
    """Needs the password and a fresh code, so a stolen session is not enough."""
    row = await own_account(request, user, body.password)
    if not row.totp_on:
        raise HTTPException(409, "Two-step login is already off")
    count_attempt((user, "mfa-off"))
    if not await mfa.use_code(request.app.state.sessions, row, body.code):
        raise HTTPException(403, "That code is wrong or was already used")
    clear_attempts((user, "mfa-off"))
    async with request.app.state.sessions() as db:
        row = await db.get(Account, user)
        row.totp_on, row.totp_secret, row.recovery_codes, row.totp_last_step = False, None, None, None
        row.session_version += 1
        await db.commit()
    await record(request, "MFA_DISABLED", user, user, {"username": user})
    return await begin(request, response, user_of(row), row.session_version)
