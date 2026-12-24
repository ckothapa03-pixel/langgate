"""JWT login and role checks. Demo users only: replace with a users table or OIDC."""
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
from sqlalchemy import delete

from .db import RevokedSession

# Random if unset: restarting the server then signs everyone out.
SECRET = os.getenv("JWT_SECRET_KEY") or secrets.token_urlsafe(48)
ACCESS_SECONDS = 15 * 60
REFRESH_SECONDS = 8 * 60 * 60
COOKIE = "langgate_refresh"
MAX_ATTEMPTS = 5
LOCKOUT_SECONDS = 5 * 60

# Recent sign-in attempts per (username, address). Held in memory, so it is per API
# process and clears on restart. Several instances would need this in Redis.
_attempts: dict[tuple[str, str], list[float]] = {}
_attempts_lock = threading.Lock()


def count_attempt(key: tuple[str, str]):
    """Count before checking the password, so parallel guesses cannot slip past."""
    now = time.monotonic()
    with _attempts_lock:
        for old in [k for k, times in _attempts.items() if now - times[-1] >= LOCKOUT_SECONDS]:
            del _attempts[old]
        times = [t for t in _attempts.get(key, []) if now - t < LOCKOUT_SECONDS]
        if len(times) >= MAX_ATTEMPTS:
            wait = int(LOCKOUT_SECONDS - (now - times[0])) + 1
            raise HTTPException(429, "Too many attempts. Try again later.",
                                headers={"Retry-After": str(wait)})
        _attempts[key] = [*times, now]


def hash_password(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)


_salt = secrets.token_bytes(16)
_password_hash = hash_password(os.getenv("DEMO_PASSWORD", "langgate-dev"), _salt)
USERS = {"operator": "OPERATOR", "approver": "APPROVER", "admin": "ADMIN", "auditor": "AUDITOR"}


class User(BaseModel):
    username: str
    role: str


class Login(BaseModel):
    username: str
    password: str


def make_token(username: str, kind: str, seconds: int, sid: str | None = None) -> str:
    # "sid" is shared by every token from one sign-in, so signing out can end them all.
    return jwt.encode({"sub": username, "typ": kind, "sid": sid or secrets.token_hex(16),
                       "exp": int(time.time()) + seconds}, SECRET, algorithm="HS256")


def decode(token: str, kind: str) -> dict:
    try:
        claims = jwt.decode(token, SECRET, algorithms=["HS256"],
                            options={"require": ["sub", "typ", "sid", "exp"]})
    except jwt.InvalidTokenError:
        raise HTTPException(401, "Invalid or expired token")
    if claims["typ"] != kind or claims["sub"] not in USERS:
        raise HTTPException(401, "Invalid or expired token")
    return claims


async def read_token(request: Request, token: str, kind: str) -> tuple[User, str]:
    claims = decode(token, kind)
    async with request.app.state.sessions() as db:
        if await db.get(RevokedSession, claims["sid"]):
            raise HTTPException(401, "You have signed out")
    # The role comes from the server, never from the client.
    return User(username=claims["sub"], role=USERS[claims["sub"]]), claims["sid"]


def seconds_left(token: str) -> float:
    return jwt.decode(token, SECRET, algorithms=["HS256"])["exp"] - time.time()


def require(*roles: str):
    bearer = HTTPBearer(auto_error=False)

    async def dependency(request: Request,
                   creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> str:
        if not creds:
            raise HTTPException(401, "Not signed in")
        user, _ = await read_token(request, creds.credentials, "access")
        if user.role not in roles:
            raise HTTPException(403, "Insufficient role")
        request.state.role = user.role
        return user.username
    return dependency


router = APIRouter(prefix="/api/v1/auth", tags=["Auth"])


def session(response: Response, user: User, sid: str | None = None) -> dict:
    sid = sid or secrets.token_hex(16)
    response.set_cookie(
        COOKIE, make_token(user.username, "refresh", REFRESH_SECONDS, sid),
        max_age=REFRESH_SECONDS, httponly=True, samesite="strict", path="/api/v1/auth",
        secure=os.getenv("COOKIE_SECURE") == "true")
    return {"access_token": make_token(user.username, "access", ACCESS_SECONDS, sid),
            "user": user.model_dump()}


@router.post("/login")
def login(body: Login, request: Request, response: Response):
    key = (body.username, request.client.host if request.client else "")
    count_attempt(key)
    valid = hmac.compare_digest(hash_password(body.password, _salt), _password_hash)
    if not valid or body.username not in USERS:
        raise HTTPException(401, "Wrong username or password")
    with _attempts_lock:
        _attempts.pop(key, None)  # a correct password starts the count again
    return session(response, User(username=body.username, role=USERS[body.username]))


@router.post("/refresh")
async def refresh(request: Request, response: Response,
                  langgate_refresh: str | None = Cookie(None)):
    if not langgate_refresh:
        raise HTTPException(401, "Not signed in")
    user, sid = await read_token(request, langgate_refresh, "refresh")
    return session(response, user, sid)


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
