"""Sign in or register with Google or GitHub. Each is off until its client ID and secret are set.

The provider must report a verified email address. An existing account is linked to that identity
on first use. A new address goes to organization setup, and only when sign-up is open.
"""
import asyncio
import base64
import hashlib
import logging
import os
import secrets
import time
from urllib.parse import urlencode

import httpx
import jwt
from fastapi import APIRouter, Cookie, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select, update

from . import accounts, auth, sso, tenant
from .db import Account

router = APIRouter(prefix="/api/v1/auth/social", tags=["Auth"])
STATE_COOKIE = "langgate_social"
COOKIE_PATH = "/api/v1/auth/social"
log = logging.getLogger("langgate.social")

PROVIDERS = {
    "google": {"authorize": "https://accounts.google.com/o/oauth2/v2/auth",
               "token": "https://oauth2.googleapis.com/token",
               "keys": "https://www.googleapis.com/oauth2/v3/certs",
               "scope": "openid email profile"},
    "github": {"authorize": "https://github.com/login/oauth/authorize",
               "token": "https://github.com/login/oauth/access_token",
               "scope": "read:user user:email"},
}


def setting(provider: str, name: str) -> str:
    return os.getenv(f"{provider.upper()}_{name}", "").strip()


def enabled(provider: str) -> bool:
    return bool(setting(provider, "CLIENT_ID") and setting(provider, "CLIENT_SECRET"))


def redirect_uri(provider: str) -> str:
    base = os.getenv("APP_URL", "http://localhost:4200").rstrip("/")
    return f"{base}{COOKIE_PATH}/{provider}/callback"


async def exchange(provider: str, code: str, verifier: str) -> dict:
    async with httpx.AsyncClient(timeout=10) as client:
        response = await client.post(PROVIDERS[provider]["token"], headers={"Accept": "application/json"},
                                     data={"grant_type": "authorization_code", "code": code,
                                           "code_verifier": verifier,
                                           "redirect_uri": redirect_uri(provider),
                                           "client_id": setting(provider, "CLIENT_ID"),
                                           "client_secret": setting(provider, "CLIENT_SECRET")})
    response.raise_for_status()
    return response.json()


async def github_get(path: str, access_token: str):
    async with httpx.AsyncClient(timeout=10) as client:
        response = await client.get("https://api.github.com" + path, headers={
            "Authorization": f"Bearer {access_token}", "Accept": "application/vnd.github+json"})
    response.raise_for_status()
    return response.json()


async def identity(provider: str, answer: dict, nonce: str) -> tuple[str, str, str]:
    """Verified email address, the provider's permanent ID for this person, and their name."""
    if provider == "google":
        token = answer["id_token"]
        key = await asyncio.to_thread(sso.signing_key, PROVIDERS["google"]["keys"], token)
        claims = jwt.decode(token, key, algorithms=["RS256"],
                            audience=setting("google", "CLIENT_ID"),
                            issuer=["https://accounts.google.com", "accounts.google.com"],
                            options={"require": ["exp", "aud", "iss", "sub", "nonce"]})
        if claims["nonce"] != nonce:
            raise ValueError("nonce does not match")
        if claims.get("email_verified") is not True:
            raise ValueError("email is not verified")
        return claims["email"].lower(), f"google|{claims['sub']}", claims.get("name") or ""
    user = await github_get("/user", answer["access_token"])
    emails = await github_get("/user/emails", answer["access_token"])
    email = next((e["email"] for e in emails if e.get("primary") and e.get("verified")), None)
    if not email:
        raise ValueError("email is not verified")
    return email.lower(), f"github|{user['id']}", user.get("name") or ""


@router.get("")
async def status():
    return {name: enabled(name) for name in PROVIDERS}


@router.get("/{provider}/login")
async def start(provider: str):
    if provider not in PROVIDERS or not enabled(provider):
        raise HTTPException(404, "This way of signing in is not set up")
    state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=")
    response = RedirectResponse(PROVIDERS[provider]["authorize"] + "?" + urlencode({
        "response_type": "code", "client_id": setting(provider, "CLIENT_ID"),
        "scope": PROVIDERS[provider]["scope"], "redirect_uri": redirect_uri(provider),
        "state": state, "nonce": nonce, "code_challenge": challenge.decode(),
        "code_challenge_method": "S256"}), status_code=303)
    cookie = jwt.encode({"state": state, "nonce": nonce, "verifier": verifier, "provider": provider,
                         "typ": "social", "exp": int(time.time()) + 600}, auth.SECRET,
                        algorithm="HS256")
    response.set_cookie(STATE_COOKIE, cookie, max_age=600, httponly=True, samesite="lax",
                        path=COOKIE_PATH, secure=os.getenv("COOKIE_SECURE") == "true")
    return response


def back(where: str) -> RedirectResponse:
    response = RedirectResponse(where, status_code=303)
    response.delete_cookie(STATE_COOKIE, path=COOKIE_PATH)
    return response


@router.get("/{provider}/callback")
async def callback(provider: str, request: Request, code: str = "", state: str = "",
                   langgate_social: str | None = Cookie(None)):
    if provider not in PROVIDERS or not enabled(provider) or not code or not langgate_social:
        return back("/?sso_error=1")
    try:
        saved = jwt.decode(langgate_social, auth.SECRET, algorithms=["HS256"])
        if (saved.get("typ") != "social" or saved["provider"] != provider
                or not secrets.compare_digest(saved["state"], state)):
            raise ValueError("state does not match")
        answer = await exchange(provider, code, saved["verifier"])
        email, who, name = await identity(provider, answer, saved["nonce"])
    except (jwt.PyJWTError, httpx.HTTPError, KeyError, ValueError) as exc:
        log.warning("Sign-in with %s failed: %s", provider, type(exc).__name__)
        return back("/?sso_error=1")
    subject = hashlib.sha256(who.encode()).hexdigest()
    async with request.app.state.sessions() as db:
        with tenant.system():
            row = await db.get(Account, email)
    if not row and accounts.signup_allowed():
        # The provider has proved the address. They sign in this way, so the password is random.
        fields = await asyncio.to_thread(auth.password_fields, secrets.token_urlsafe(32))
        token = await accounts.create_invite(request.app.state.sessions, "signup", email, {
            "full_name": name[:120], "sso_subject": subject, **fields})
        return back(f"/verify#token={token}")
    if not row or not row.active:
        return back("/?sso_error=no_account")
    if row.totp_on:  # two-step login must not be skipped by signing in another way
        return back("/?sso_error=two_step")
    tenant.current.set(row.org_id)
    async with request.app.state.sessions() as db:
        await db.execute(update(Account).where(Account.username == email,
                                               Account.sso_subject.is_(None))
                         .values(sso_subject=subject))
        await db.commit()
        linked = await db.scalar(select(Account.sso_subject).where(Account.username == email))
    if linked != subject:
        log.warning("Sign-in with %s refused: a different identity is linked", provider)
        return back("/?sso_error=1")
    response = back("/")
    await auth.begin(request, response, auth.user_of(row), row.session_version)
    return response
