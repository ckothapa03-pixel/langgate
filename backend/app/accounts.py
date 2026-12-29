"""Creating an organization and inviting people into it. Both are proved by an emailed link.

Public sign-up is off unless ALLOW_SIGNUP=true. Answers never say whether an email address is
already registered, so nobody can use these forms to find out who has an account.
"""
import asyncio
import hashlib
import logging
import os
import re
import secrets
import time
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select

from . import audit, auth, notify, policies, ratelimit, settings, tenant
from .db import Account, Invite, Organization

LINK_SECONDS = 24 * 60 * 60
EMAIL = re.compile(r"[a-z0-9_.+-]+@[a-z0-9-]+(\.[a-z0-9-]+)+")
SENT = "If that address can be used, we have sent it a link."
log = logging.getLogger("langgate.accounts")
router = APIRouter(prefix="/api/v1", tags=["Accounts"])


def signup_allowed() -> bool:
    return os.getenv("ALLOW_SIGNUP", "").strip().lower() == "true"


def clean_email(value: str) -> str:
    email = value.strip().lower()
    if len(email) > 128 or not EMAIL.fullmatch(email):
        raise HTTPException(422, "Enter a valid email address")
    return email


def check_password(password: str):
    if len(password) < settings.MIN_PASSWORD or password == settings.PUBLIC_PASSWORD:
        raise HTTPException(422, f"Use at least {settings.MIN_PASSWORD} characters")


async def send_link(email: str, subject: str, path: str, token: str):
    # The address comes from our own setting, never from the request's Host header.
    link = f"{os.getenv('APP_URL', 'http://localhost:4200').rstrip('/')}/#{path}={token}"
    if os.getenv("SMTP_HOST"):
        await asyncio.to_thread(
            notify.send_email, f"{subject}: {link}\n\nThe link works once, for 24 hours.", email, subject)
    elif settings.production():
        log.error("Cannot send %s: set SMTP_HOST", path)
    else:  # local development has no mail server
        log.warning("No mail server, so here is the %s link: %s", path, link)


async def create_invite(sessions, kind: str, email: str, data: dict) -> str:
    token = secrets.token_urlsafe(32)
    async with sessions() as db:
        await db.execute(delete(Invite).where(Invite.expires_at <= time.time()))
        # A new link replaces the old one for the same purpose.
        for old in await db.scalars(select(Invite).where(Invite.kind == kind, Invite.email == email)):
            if old.data.get("org_id") == data.get("org_id"):
                await db.delete(old)
        db.add(Invite(token_hash=hashlib.sha256(token.encode()).hexdigest(), kind=kind,
                      email=email, data=data, expires_at=time.time() + LINK_SECONDS))
        await db.commit()
    return token


async def claim_invite(db, token: str, kind: str) -> Invite:
    """Take the link out of use. It can only be used once, even if sent twice at once."""
    digest = hashlib.sha256(token.encode()).hexdigest()
    row = await db.get(Invite, digest)
    if not row or row.kind != kind or row.expires_at <= time.time():
        raise HTTPException(400, "This link is wrong, used or too old. Ask for a new one.")
    used = await db.execute(delete(Invite).where(Invite.token_hash == digest))
    if used.rowcount != 1:
        raise HTTPException(400, "This link was already used")
    return row


async def account_exists(sessions, email: str) -> bool:
    async with sessions() as db:
        with tenant.system():
            return bool(await db.scalar(select(Account.username).where(Account.username == email)))


async def limit(request: Request, what: str, value: str):
    address = request.client.host if request.client else ""
    for key, most in (((what, address), 10), ((what, "to", value), 3)):
        auth.count_attempt(key, most)
        await ratelimit.shared_limit(":".join(key), most, auth.LOCKOUT_SECONDS)


@router.get("/auth/signup")
async def signup_status():
    # The operator's own documents, shown next to the box people tick.
    return {"enabled": signup_allowed(), "terms_url": os.getenv("TERMS_URL", ""),
            "privacy_url": os.getenv("PRIVACY_URL", "")}


class SignUp(BaseModel):
    full_name: str = Field(min_length=1, max_length=120)
    email: str = Field(max_length=128)
    password: str = Field(max_length=128)
    organization: str = Field(min_length=2, max_length=120)
    accept_terms: bool


@router.post("/auth/signup", status_code=202)
async def sign_up(body: SignUp, request: Request):
    if not signup_allowed():
        raise HTTPException(403, "Sign-up is closed. Ask your administrator for an invitation.")
    email = clean_email(body.email)
    check_password(body.password)
    if not body.accept_terms:
        raise HTTPException(422, "Accept the terms and privacy policy to continue")
    if not body.organization.strip() or not body.full_name.strip():
        raise HTTPException(422, "Enter your name and your organization's name")
    await limit(request, "signup", email)
    fields = await asyncio.to_thread(auth.password_fields, body.password)
    sessions = request.app.state.sessions
    if not await account_exists(sessions, email):
        token = await create_invite(sessions, "signup", email, {
            "organization": body.organization.strip(), "full_name": body.full_name.strip(), **fields})
        await send_link(email, "Confirm your email for LangGate", "verify", token)
    return {"message": SENT}


class Token(BaseModel):
    token: str = Field(max_length=128)


@router.post("/auth/verify", status_code=201)
async def verify(body: Token, request: Request):
    """The emailed link was opened: only now is the organization created."""
    if not signup_allowed():
        raise HTTPException(403, "Sign-up is closed")
    sessions = request.app.state.sessions
    org_id = uuid.uuid4().hex
    with tenant.use(org_id):
        async with sessions() as db:
            invite = await claim_invite(db, body.token, "signup")
            if await account_exists(sessions, invite.email):
                raise HTTPException(409, "This email already has an account. Sign in instead.")
            data = invite.data
            db.add(Organization(id=org_id, name=data["organization"]))
            db.add(Account(username=invite.email, role="ADMIN", password_salt=data["password_salt"],
                           password_hash=data["password_hash"]))
            await db.commit()
        await policies.seed(sessions)
        await audit.append(sessions, request_id=org_id, thread_id="organization",
                           event_type="ORG_CREATED", actor_id=invite.email)
    return {"username": invite.email, "organization": data["organization"]}


class NewInvitation(BaseModel):
    email: str = Field(max_length=128)
    role: str = Field(pattern="^(OPERATOR|APPROVER|FINANCE_APPROVER|ADMIN|AUDITOR)$")


@router.post("/invitations", status_code=202)
async def invite(body: NewInvitation, request: Request,
                 admin: str = Depends(auth.require("ADMIN"))):
    email = clean_email(body.email)
    await limit(request, "invite", email)
    sessions = request.app.state.sessions
    async with sessions() as db:
        organization = await db.get(Organization, tenant.org())
    token = await create_invite(sessions, "join", email, {
        "org_id": organization.id, "organization": organization.name,
        "role": body.role, "invited_by": admin})
    await send_link(email, f"Join {organization.name} on LangGate", "join", token)
    await audit.append(sessions, request_id=email, thread_id="users",
                       event_type="USER_INVITED", actor_id=admin, after_state={"role": body.role})
    return {"message": "Invitation sent. It works once, for 24 hours."}


class Accept(BaseModel):
    token: str = Field(max_length=128)
    password: str = Field(max_length=128)


@router.post("/auth/accept", status_code=201)
async def accept(body: Accept, request: Request):
    check_password(body.password)
    sessions = request.app.state.sessions
    fields = await asyncio.to_thread(auth.password_fields, body.password)
    async with sessions() as db:
        invite = await claim_invite(db, body.token, "join")
        if await account_exists(sessions, invite.email):
            raise HTTPException(409, "This email already has an account. Each email can belong "
                                     "to one organization.")
        with tenant.use(invite.data["org_id"]):
            db.add(Account(username=invite.email, role=invite.data["role"], **fields))
            await db.commit()
    with tenant.use(invite.data["org_id"]):
        await audit.append(sessions, request_id=invite.email, thread_id="users",
                           event_type="USER_JOINED", actor_id=invite.email)
    return {"username": invite.email, "organization": invite.data["organization"]}


@router.get("/organization")
async def organization(request: Request, user: str = Depends(
        auth.require("OPERATOR", "APPROVER", "ADMIN", "AUDITOR"))):
    async with request.app.state.sessions() as db:
        row = await db.get(Organization, tenant.org())
        members = await db.scalar(select(func.count()).select_from(Account))
    return {"name": row.name, "members": members, "built_in_workflows": tenant.is_default()}
