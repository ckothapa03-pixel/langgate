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

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError

from . import audit, auth, notify, policies, ratelimit, settings, tenant
from .db import Account, Invite, Organization

LINK_SECONDS = 24 * 60 * 60
KEEP_SECONDS = 30 * 24 * 3600
RESET_SECONDS = 60 * 60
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


async def send_link(email: str, subject: str, path: str, token: str, lasts: str = "24 hours"):
    # The address comes from our own setting, never from the request's Host header.
    link = f"{os.getenv('APP_URL', 'http://localhost:4200').rstrip('/')}/{path}#token={token}"
    if os.getenv("SMTP_HOST"):
        await asyncio.to_thread(
            notify.send_email, f"{subject}: {link}\n\nThe link works once, for {lasts}.", email, subject)
    elif settings.production():
        log.error("Cannot send %s: set SMTP_HOST", path)
    else:  # local development has no mail server
        log.warning("No mail server, so here is the %s link: %s", path, link)


async def create_invite(sessions, kind: str, email: str, data: dict,
                        seconds: int = LINK_SECONDS) -> str:
    token = secrets.token_urlsafe(32)
    async with sessions() as db:
        # Old links stay a while, so an admin can see that they expired.
        await db.execute(delete(Invite).where(Invite.expires_at <= time.time() - KEEP_SECONDS))
        # A new link replaces the old one for the same purpose.
        for old in await db.scalars(select(Invite).where(Invite.kind == kind, Invite.email == email)):
            if old.data.get("org_id") == data.get("org_id"):
                await db.delete(old)
        db.add(Invite(token_hash=hashlib.sha256(token.encode()).hexdigest(), kind=kind,
                      email=email, data=data, expires_at=time.time() + seconds))
        await db.commit()
    return token


async def find_invite(db, token: str, kind: str) -> Invite:
    row = await db.get(Invite, hashlib.sha256(token.encode()).hexdigest())
    if not row or row.kind != kind or row.expires_at <= time.time():
        raise HTTPException(400, "This link is wrong, used or too old. Ask for a new one.")
    return row


async def claim_invite(db, token: str, kind: str) -> Invite:
    """Take the link out of use. It can only be used once, even if sent twice at once."""
    row = await find_invite(db, token, kind)
    digest = row.token_hash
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
    accept_terms: bool


@router.post("/auth/signup", status_code=202)
async def sign_up(body: SignUp, request: Request):
    if not signup_allowed():
        raise HTTPException(403, "Sign-up is closed. Ask your administrator for an invitation.")
    email = clean_email(body.email)
    check_password(body.password)
    if not body.accept_terms:
        raise HTTPException(422, "Accept the terms and privacy policy to continue")
    if not body.full_name.strip():
        raise HTTPException(422, "Enter your full name")
    await limit(request, "signup", email)
    fields = await asyncio.to_thread(auth.password_fields, body.password)
    sessions = request.app.state.sessions
    if not await account_exists(sessions, email):
        token = await create_invite(sessions, "signup", email, {
            "full_name": body.full_name.strip(), **fields})
        await send_link(email, "Confirm your email for LangGate", "verify", token)
    return {"message": SENT}


class Token(BaseModel):
    token: str = Field(max_length=128)


@router.post("/auth/verify/check")
async def check_verification(body: Token, request: Request):
    """The link proves the email address. It stays usable until the organization is set up."""
    if not signup_allowed():
        raise HTTPException(403, "Sign-up is closed")
    async with request.app.state.sessions() as db:
        return {"email": (await find_invite(db, body.token, "signup")).email}


@router.post("/auth/invitation")
async def invitation(body: Token, request: Request):
    """What the invited person sees before accepting. Only the emailed link opens it."""
    async with request.app.state.sessions() as db:
        row = await find_invite(db, body.token, "join")
    return {"email": row.email, "role": row.data["role"], "organization": row.data["organization"]}


class Verify(Token):
    organization: str = Field(min_length=2, max_length=120)
    slug: str = Field(min_length=2, max_length=50, pattern="^[a-z0-9]+(-[a-z0-9]+)*$")
    type: str = Field(pattern="^(Company|Startup|Agency|Non-profit|Education|Personal)$")
    team_size: str = Field(pattern=r"^(1-10|11-50|51-200|201-1000|1000\+)$")
    workspace: str = Field(min_length=1, max_length=80)


@router.post("/auth/verify", status_code=201)
async def verify(body: Verify, request: Request):
    """The emailed link was opened: only now is the organization set up."""
    if not signup_allowed():
        raise HTTPException(403, "Sign-up is closed")
    name = body.organization.strip()
    if len(name) < 2:
        raise HTTPException(422, "Enter your organization's name")
    sessions = request.app.state.sessions
    org_id = uuid.uuid4().hex
    with tenant.use(org_id):
        async with sessions() as db:
            invite = await claim_invite(db, body.token, "signup")
            if await account_exists(sessions, invite.email):
                raise HTTPException(409, "This email already has an account. Sign in instead.")
            data = invite.data
            taken = "That organization slug is taken. Choose another."
            if await db.scalar(select(Organization.id).where(Organization.slug == body.slug)):
                raise HTTPException(409, taken)  # nothing is saved, so the link still works
            db.add(Organization(id=org_id, name=name, slug=body.slug, type=body.type,
                                team_size=body.team_size, workspace=body.workspace.strip()))
            db.add(Account(username=invite.email, role="ADMIN", full_name=data.get("full_name"),
                           sso_subject=data.get("sso_subject"),
                           password_salt=data["password_salt"],
                           password_hash=data["password_hash"]))
            try:
                await db.commit()
            except IntegrityError:  # two people took the same slug at the same moment
                raise HTTPException(409, taken)
        await policies.seed(sessions)
        await audit.append(sessions, request_id=org_id, thread_id="organization",
                           event_type="ORG_CREATED", actor_id=invite.email)
    return {"username": invite.email, "organization": name}


class Forgot(BaseModel):
    email: str = Field(max_length=128)


@router.post("/auth/forgot", status_code=202)
async def forgot_password(body: Forgot, request: Request, after: BackgroundTasks):
    email = clean_email(body.email)
    await limit(request, "forgot", email)
    sessions = request.app.state.sessions
    async with sessions() as db:
        with tenant.system():
            row = await db.get(Account, email)
    if row and row.active:
        token = await create_invite(sessions, "reset", email, {"version": row.session_version},
                                    RESET_SECONDS)
        # Sent after the answer, so its timing does not show whether the account exists.
        after.add_task(send_link, email, "Reset your LangGate password", "reset", token, "1 hour")
    return {"message": SENT}


class Reset(Token):
    password: str = Field(max_length=128)


@router.post("/auth/reset", status_code=204)
async def reset_password(body: Reset, request: Request):
    """Sets a new password and ends every sign-in. Two-step login stays on."""
    check_password(body.password)
    fields = await asyncio.to_thread(auth.password_fields, body.password)
    sessions = request.app.state.sessions
    wrong = HTTPException(400, "This link is wrong, used or too old. Ask for a new one.")
    async with sessions() as db:
        invite = await claim_invite(db, body.token, "reset")
        with tenant.system():
            row = await db.get(Account, invite.email)
        # A password changed or an account disabled since the link was sent cancels it.
        if not row or not row.active or row.session_version != invite.data["version"]:
            raise wrong
        with tenant.use(row.org_id):
            await db.execute(update(Account).where(Account.username == row.username)
                             .values(session_version=Account.session_version + 1, **fields))
            await db.commit()
    with tenant.use(row.org_id):
        await audit.append(sessions, request_id=row.username, thread_id="users",
                           event_type="PASSWORD_RESET", actor_id=row.username)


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


async def own_invitations(db) -> list[Invite]:
    """This organization's invitations. The table is shared, so the filter is here."""
    rows = await db.scalars(select(Invite).where(Invite.kind == "join"))
    return [r for r in rows if r.data.get("org_id") == tenant.org()]


@router.get("/invitations")
async def list_invitations(request: Request, admin: str = Depends(auth.require("ADMIN"))):
    async with request.app.state.sessions() as db:
        rows = await own_invitations(db)
    now = time.time()

    def state(row):
        if row.data.get("revoked"):
            return "revoked"
        return "expired" if row.expires_at <= now else "pending"

    return [{"id": r.token_hash, "email": r.email, "role": r.data["role"], "status": state(r),
             "resent": bool(r.data.get("resent")), "invited_by": r.data.get("invited_by"),
             "expires_at": r.expires_at}
            for r in sorted(rows, key=lambda r: -r.expires_at)]


async def own_invitation(db, invitation_id: str) -> Invite:
    row = next((r for r in await own_invitations(db) if r.token_hash == invitation_id), None)
    if not row:
        raise HTTPException(404, "Invitation not found")
    return row


@router.post("/invitations/{invitation_id}/revoke", status_code=204)
async def revoke_invitation(invitation_id: str, request: Request,
                            admin: str = Depends(auth.require("ADMIN"))):
    sessions = request.app.state.sessions
    async with sessions() as db:
        row = await own_invitation(db, invitation_id)
        row.expires_at = min(row.expires_at, time.time())  # the link stops working now
        row.data = {**row.data, "revoked": True}
        email = row.email
        await db.commit()
    await audit.append(sessions, request_id=email, thread_id="users",
                       event_type="INVITE_REVOKED", actor_id=admin)


@router.post("/invitations/{invitation_id}/resend", status_code=202)
async def resend_invitation(invitation_id: str, request: Request,
                            admin: str = Depends(auth.require("ADMIN"))):
    sessions = request.app.state.sessions
    async with sessions() as db:
        row = await own_invitation(db, invitation_id)
    email, data = row.email, {**row.data, "resent": True, "revoked": False}
    await limit(request, "invite", email)
    if await account_exists(sessions, email):
        raise HTTPException(409, "This email already has an account")
    token = await create_invite(sessions, "join", email, data)
    await send_link(email, f"Join {data['organization']} on LangGate", "join", token)
    await audit.append(sessions, request_id=email, thread_id="users",
                       event_type="INVITE_RESENT", actor_id=admin)
    return {"message": "Invitation sent again. The old link no longer works."}


@router.post("/users/{username}/reset-link")
async def reset_link(username: str, request: Request,
                     admin: str = Depends(auth.require("ADMIN"))):
    """A one-hour link so the person picks their own password. The admin never sees it.

    A username that is not an email address has nowhere to send it, so the admin gets
    the link to hand over.
    """
    sessions = request.app.state.sessions
    async with sessions() as db:
        row = await db.get(Account, username)  # this organization only
    if not row or not row.active:
        raise HTTPException(404, "User not found or disabled")
    if "@" in username and settings.production() and not os.getenv("SMTP_HOST"):
        raise HTTPException(409, "Email is not set up on this server (SMTP_HOST)")
    await limit(request, "reset-link", username)
    token = await create_invite(sessions, "reset", username, {"version": row.session_version},
                                RESET_SECONDS)
    await audit.append(sessions, request_id=username, thread_id="users",
                       event_type="RESET_LINK_CREATED", actor_id=admin)
    if "@" in username:
        await send_link(username, "Reset your LangGate password", "reset", token, "1 hour")
        return {"sent": True, "link": None}
    base = os.getenv("APP_URL", "http://localhost:4200").rstrip("/")
    return {"sent": False, "link": f"{base}/reset#token={token}"}


class OrganizationName(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    workspace: str = Field(default="", max_length=80)


@router.patch("/organization")
async def rename_organization(body: OrganizationName, request: Request,
                              admin: str = Depends(auth.require("ADMIN"))):
    name, workspace = body.name.strip(), body.workspace.strip()
    if len(name) < 2:
        raise HTTPException(422, "Enter your organization's name")
    sessions = request.app.state.sessions
    async with sessions() as db:
        row = await db.get(Organization, tenant.org())
        before = {"name": row.name, "workspace": row.workspace}
        row.name, row.workspace = name, workspace or None
        await db.commit()
    await audit.append(sessions, request_id=tenant.org(), thread_id="organization",
                       event_type="ORG_UPDATED", actor_id=admin, before_state=before,
                       after_state={"name": name, "workspace": workspace or None})
    return {"name": name, "workspace": workspace or None}


class Accept(BaseModel):
    full_name: str = Field(default="", max_length=120)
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
            db.add(Account(username=invite.email, role=invite.data["role"],
                           full_name=body.full_name.strip() or None, **fields))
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
        full_name = await db.scalar(select(Account.full_name).where(Account.username == user))
    return {"name": row.name, "slug": row.slug, "workspace": row.workspace, "full_name": full_name, "members": members, "built_in_workflows": tenant.is_default()}
