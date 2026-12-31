"""JWT login and role checks, with users stored in the database."""
import asyncio
import hashlib
import hmac
import os
import secrets
import threading
import time

import jwt
from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from . import tenant
from . import audit, mfa, ratelimit
from .db import Account, RevokedSession, SessionToken

# Random if unset: restarting the server then signs everyone out.
SECRET = os.getenv("JWT_SECRET_KEY") or secrets.token_urlsafe(48)
ACCESS_SECONDS = 15 * 60
REFRESH_SECONDS = 8 * 60 * 60
MAX_SESSION_SECONDS = 12 * 60 * 60  # then sign in again, however active
REUSE_GRACE_SECONDS = 30
COOKIE = "langgate_refresh"
MAX_ATTEMPTS = 5
# Per username from all addresses together, because an address can be faked.
MAX_ACCOUNT_ATTEMPTS = 20
LOCKOUT_SECONDS = 5 * 60

# Recent sign-in attempts per (username, address) and per (username,). Held in memory, so it is per API
# process and clears on restart. Several instances would need this in Redis.
_attempts: dict[tuple[str, ...], list[float]] = {}
_attempts_lock = threading.Lock()


def count_attempt(key: tuple[str, ...], limit: int | None = None):
    """Count before checking the password, so parallel guesses cannot slip past."""
    now = time.monotonic()
    with _attempts_lock:
        for old in [k for k, times in _attempts.items() if now - times[-1] >= LOCKOUT_SECONDS]:
            del _attempts[old]
        times = [t for t in _attempts.get(key, []) if now - t < LOCKOUT_SECONDS]
        if len(times) >= (limit or MAX_ATTEMPTS):
            wait = int(LOCKOUT_SECONDS - (now - times[0])) + 1
            raise HTTPException(429, "Too many attempts. Try again later.",
                                headers={"Retry-After": str(wait)})
        _attempts[key] = [*times, now]


def clear_attempts(key: tuple[str, ...]):
    with _attempts_lock:
        _attempts.pop(key, None)


def hash_password(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)


ROLES = ("OPERATOR", "APPROVER", "FINANCE_APPROVER", "ADMIN", "AUDITOR")
STARTER_USERS = {"operator": "OPERATOR", "approver": "APPROVER", "admin": "ADMIN", "auditor": "AUDITOR"}


def password_fields(password: str) -> dict:
    salt = secrets.token_bytes(16)
    return {"password_salt": salt.hex(), "password_hash": hash_password(password, salt).hex()}


def password_matches(password: str, row: Account | None) -> bool:
    # Hash even for unknown users, so response time does not reveal which names exist.
    salt = bytes.fromhex(row.password_salt) if row else bytes(16)
    digest = hash_password(password, salt).hex()
    return hmac.compare_digest(digest, row.password_hash if row else "0" * 128)


async def seed_starter_users(sessions):
    """Create the four starter users, only when there are no users at all."""
    async with sessions() as db:
        with tenant.system():
            existing = await db.scalar(select(Account.username).limit(1))
        if existing:
            return
        password = os.getenv("STARTER_PASSWORD", "langgate-dev")
        db.add_all(Account(username=name, role=role, **password_fields(password))
                   for name, role in STARTER_USERS.items())
        await db.commit()


class User(BaseModel):
    username: str
    role: str
    mfa: bool = False  # two-step login is on
    mfa_needed: bool = False  # this role must turn it on before doing anything else


MFA_ROLES = ("APPROVER", "FINANCE_APPROVER", "ADMIN")


def user_of(row: Account) -> User:
    # Imported here because settings imports this module.
    from .settings import mfa_required
    return User(username=row.username, role=row.role, mfa=bool(row.totp_on),
                mfa_needed=mfa_required() and row.role in MFA_ROLES and not row.totp_on)


class Login(BaseModel):
    username: str
    password: str
    code: str = ""  # from the authenticator app, or a recovery code


def make_token(username: str, kind: str, seconds: int, sid: str | None = None,
               ver: int = 1, started: int | None = None, jti: str | None = None) -> str:
    # "sid" is shared by every token from one sign-in, so signing out can end them all.
    now = int(time.time())
    return jwt.encode({"sub": username, "typ": kind, "sid": sid or secrets.token_hex(16), "ver": ver,
                       "exp": now + seconds, "start": started or now,
                       "jti": jti or secrets.token_hex(16)}, SECRET, algorithm="HS256")


def decode(token: str, kind: str) -> dict:
    # While JWT_SECRET_KEY is being changed, sign-ins made with the old one still work.
    old = os.getenv("JWT_SECRET_KEY_OLD", "")
    for secret in filter(None, (SECRET, old)):
        try:
            claims = jwt.decode(token, secret, algorithms=["HS256"],
                                options={"require": ["sub", "typ", "sid", "ver", "exp"]})
            break
        except jwt.InvalidTokenError:
            continue
    else:
        raise HTTPException(401, "Invalid or expired token")
    if claims["typ"] != kind:
        raise HTTPException(401, "Invalid or expired token")
    return claims


async def read_token(request: Request, token: str, kind: str) -> tuple[User, str]:
    claims = decode(token, kind)
    async with request.app.state.sessions() as db:
        if await db.get(RevokedSession, claims["sid"]):
            raise HTTPException(401, "You have signed out")
        with tenant.system():
            row = await db.get(Account, claims["sub"])
    if not row or not row.active or row.session_version != claims["ver"]:
        raise HTTPException(401, "This sign-in is no longer valid")
    # Everything this request does from here on is limited to the user's organization.
    tenant.current.set(row.org_id)
    # The role is read from the database each time, so a change applies at once.
    return user_of(row), claims["sid"]


def seconds_left(token: str) -> float:
    return jwt.decode(token, SECRET, algorithms=["HS256"])["exp"] - time.time()


def require(*roles: str, before_mfa: bool = False):
    bearer = HTTPBearer(auto_error=False)

    async def dependency(request: Request,
                   creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> str:
        if not creds:
            raise HTTPException(401, "Not signed in")
        user, request.state.sid = await read_token(request, creds.credentials, "access")
        # A finance approver can do everything an approver can.
        finance = user.role == "FINANCE_APPROVER" and "APPROVER" in roles
        if user.role not in roles and not finance:
            raise HTTPException(403, "Insufficient role")
        if user.mfa_needed and not before_mfa:
            raise HTTPException(403, "Set up two-step login first")
        request.state.role = user.role
        audit.actor_role.set(user.role)
        return user.username
    return dependency


router = APIRouter(prefix="/api/v1/auth", tags=["Auth"])


def session(response: Response, user: User, ver: int, sid: str | None = None,
            started: int | None = None, jti: str | None = None) -> dict:
    sid = sid or secrets.token_hex(16)
    started = started or int(time.time())
    lifetime = min(REFRESH_SECONDS, started + MAX_SESSION_SECONDS - int(time.time()))
    if lifetime <= 0:
        raise HTTPException(401, "Your sign-in is too old. Sign in again.")
    response.set_cookie(
        COOKIE, make_token(user.username, "refresh", lifetime, sid, ver, started, jti),
        max_age=lifetime, httponly=True, samesite="strict", path="/api/v1/auth",
        secure=os.getenv("COOKIE_SECURE") == "true")
    return {"access_token": make_token(user.username, "access", ACCESS_SECONDS, sid, ver),
            "user": user.model_dump()}


async def begin(request: Request, response: Response, user: User, ver: int) -> dict:
    """A new sign-in, remembered so its owner can see it and end it."""
    sid, jti, now = secrets.token_hex(16), secrets.token_hex(16), time.time()
    async with request.app.state.sessions() as db:
        await db.execute(delete(SessionToken).where(SessionToken.expires_at < now))
        db.add(SessionToken(
            sid=sid, current=jti, previous=jti, rotated_at=now, created_at=now,
            expires_at=now + MAX_SESSION_SECONDS, username=user.username, version=ver,
            device=request.headers.get("user-agent", "")[:256],
            ip=(request.client.host if request.client else "")[:45]))
        await db.commit()
    return session(response, user, ver, sid, jti=jti)


@router.post("/login")
async def login(body: Login, request: Request, response: Response):
    key = (body.username, request.client.host if request.client else "")
    count_attempt(key)
    shared_key = "login:" + ":".join(key)
    await ratelimit.shared_limit(shared_key, MAX_ATTEMPTS, LOCKOUT_SECONDS)
    # Counted second, so one blocked address cannot use up the account's allowance.
    account_key, shared_account_key = (body.username,), "login-user:" + body.username
    count_attempt(account_key, MAX_ACCOUNT_ATTEMPTS)
    await ratelimit.shared_limit(shared_account_key, MAX_ACCOUNT_ATTEMPTS, LOCKOUT_SECONDS)
    async with request.app.state.sessions() as db:
        with tenant.system():  # usernames are unique across organizations
            row = await db.get(Account, body.username)
    # scrypt is deliberately slow, so keep it off the event loop.
    valid = await asyncio.to_thread(password_matches, body.password, row)
    if not valid or not row.active:
        raise HTTPException(401, "Wrong username or password")
    tenant.current.set(row.org_id)
    # Asked only after the password is right. Wrong codes count towards the same limit.
    if row.totp_on:
        if not body.code:
            raise HTTPException(401, "Enter the code from your authenticator app")
        if not await mfa.use_code(request.app.state.sessions, row, body.code):
            raise HTTPException(401, "That code is wrong or was already used")
    with _attempts_lock:
        _attempts.pop(key, None)  # a correct password starts the count again
        _attempts.pop(account_key, None)
    await ratelimit.forget(shared_key)
    await ratelimit.forget(shared_account_key)
    return await begin(request, response, user_of(row), row.session_version)


async def rotate(sessions, username: str, sid: str, used: str) -> str:
    """Return the next token's ID. A refresh token that comes back later was copied."""
    now, new = time.time(), secrets.token_hex(16)
    async with sessions() as db:
        row = await db.get(SessionToken, sid)
        if row is None:
            await db.execute(delete(SessionToken).where(SessionToken.expires_at < now))
            db.add(SessionToken(sid=sid, current=new, previous=used, rotated_at=now,
                                expires_at=now + MAX_SESSION_SECONDS))
            try:
                await db.commit()
                return new
            except IntegrityError:  # another tab got there first
                await db.rollback()
                row = await db.get(SessionToken, sid)
        if row.current == used:
            result = await db.execute(
                update(SessionToken)
                .where(SessionToken.sid == sid, SessionToken.current == used)
                .values(current=new, previous=used, rotated_at=now))
            await db.commit()
            if result.rowcount == 1:
                return new
        await db.refresh(row)
        # Two tabs refreshing together both hold the previous token for a moment.
        if row.previous == used and now - row.rotated_at <= REUSE_GRACE_SECONDS:
            return row.current
        await db.merge(RevokedSession(sid=sid, expires_at=now + MAX_SESSION_SECONDS))
        await db.commit()
    await audit.append(sessions, request_id=username, thread_id="users",
                       event_type="SESSION_REUSED", actor_id="SYSTEM",
                       reason="An old sign-in token was used again, so the sign-in was ended")
    raise HTTPException(401, "This sign-in was ended for your safety. Sign in again.")


@router.post("/refresh")
async def refresh(request: Request, response: Response,
                  langgate_refresh: str | None = Cookie(None)):
    if not langgate_refresh:
        raise HTTPException(401, "Not signed in")
    user, sid = await read_token(request, langgate_refresh, "refresh")
    async with request.app.state.sessions() as db:
        row = await db.get(Account, user.username)
    claims = decode(langgate_refresh, "refresh")
    jti = await rotate(request.app.state.sessions, user.username, sid, claims.get("jti", ""))
    return session(response, user, row.session_version, sid, claims.get("start"), jti)


@router.post("/logout", status_code=204)
async def logout(request: Request, response: Response,
                 langgate_refresh: str | None = Cookie(None)):
    response.delete_cookie(COOKIE, path="/api/v1/auth")
    if not langgate_refresh:
        return
    try:
        sid = decode(langgate_refresh, "refresh")["sid"]
    except HTTPException:
        return  # already expired or invalid, so there is nothing to end
    now = time.time()
    async with request.app.state.sessions() as db:
        await db.execute(delete(RevokedSession).where(RevokedSession.expires_at < now))
        await db.merge(RevokedSession(sid=sid, expires_at=now + REFRESH_SECONDS))
        await db.commit()
