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


def make_token(username: str, kind: str, seconds: int) -> str:
    return jwt.encode({"sub": username, "typ": kind, "exp": int(time.time()) + seconds},
                      SECRET, algorithm="HS256")


def read_token(token: str, kind: str) -> User:
    try:
        claims = jwt.decode(token, SECRET, algorithms=["HS256"],
                            options={"require": ["sub", "typ", "exp"]})
    except jwt.InvalidTokenError:
        raise HTTPException(401, "Invalid or expired token")
    if claims["typ"] != kind or claims["sub"] not in USERS:
        raise HTTPException(401, "Invalid or expired token")
    # The role comes from the server, never from the client.
    return User(username=claims["sub"], role=USERS[claims["sub"]])


def seconds_left(token: str) -> float:
    return jwt.decode(token, SECRET, algorithms=["HS256"])["exp"] - time.time()


def require(*roles: str):
    bearer = HTTPBearer(auto_error=False)

    def dependency(request: Request,
                   creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> str:
        if not creds:
            raise HTTPException(401, "Not signed in")
        user = read_token(creds.credentials, "access")
        if user.role not in roles:
            raise HTTPException(403, "Insufficient role")
        request.state.role = user.role
        return user.username
    return dependency


router = APIRouter(prefix="/api/v1/auth", tags=["Auth"])


def session(response: Response, user: User) -> dict:
    response.set_cookie(
        COOKIE, make_token(user.username, "refresh", REFRESH_SECONDS),
        max_age=REFRESH_SECONDS, httponly=True, samesite="strict", path="/api/v1/auth",
        secure=os.getenv("COOKIE_SECURE") == "true")
    return {"access_token": make_token(user.username, "access", ACCESS_SECONDS),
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
def refresh(response: Response, langgate_refresh: str | None = Cookie(None)):
    if not langgate_refresh:
        raise HTTPException(401, "Not signed in")
    return session(response, read_token(langgate_refresh, "refresh"))


@router.post("/logout", status_code=204)
def logout(response: Response):
    response.delete_cookie(COOKIE, path="/api/v1/auth")
