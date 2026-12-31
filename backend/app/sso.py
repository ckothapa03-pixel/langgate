"""Single sign-on with any OpenID Connect provider (authorization code flow with PKCE).

It never creates accounts: an admin adds the user first, named exactly as the
provider reports them, so an outsider with a provider account gets nothing.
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
from sqlalchemy import select, update
from fastapi import APIRouter, Cookie, HTTPException, Request
from fastapi.responses import RedirectResponse

from . import tenant
from . import auth
from .db import Account

router = APIRouter(prefix="/api/v1/auth/oidc", tags=["Auth"])
STATE_COOKIE = "langgate_oidc"
log = logging.getLogger("langgate.sso")


def setting(name: str) -> str:
    return os.getenv(f"OIDC_{name}", "")


def enabled() -> bool:
    return all(setting(n) for n in ("ISSUER", "CLIENT_ID", "CLIENT_SECRET", "REDIRECT_URI"))


async def discovery() -> dict:
    url = setting("ISSUER").rstrip("/") + "/.well-known/openid-configuration"
    async with httpx.AsyncClient(timeout=10) as client:
        response = await client.get(url)
    response.raise_for_status()
    return response.json()


async def exchange(endpoint: str, code: str, verifier: str) -> str:
    async with httpx.AsyncClient(timeout=10) as client:
        response = await client.post(endpoint, data={
            "grant_type": "authorization_code", "code": code, "code_verifier": verifier,
            "redirect_uri": setting("REDIRECT_URI"), "client_id": setting("CLIENT_ID"),
            "client_secret": setting("CLIENT_SECRET")})
    response.raise_for_status()
    return response.json()["id_token"]


def signing_key(jwks_uri: str, token: str):
    return jwt.PyJWKClient(jwks_uri).get_signing_key_from_jwt(token).key


def username_from(claims: dict) -> str:
    name = setting("USERNAME_CLAIM") or "email"
    # An unverified address could belong to anyone.
    if name == "email" and claims.get("email_verified") is not True:
        raise ValueError("email is not verified")
    return str(claims[name]).lower()


@router.get("")
async def status():
    return {"enabled": enabled()}


@router.get("/login")
async def start():
    if not enabled():
        raise HTTPException(404, "Single sign-on is not set up")
    provider = await discovery()
    state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=")
    response = RedirectResponse(provider["authorization_endpoint"] + "?" + urlencode({
        "response_type": "code", "client_id": setting("CLIENT_ID"), "scope": "openid email profile",
        "redirect_uri": setting("REDIRECT_URI"), "state": state, "nonce": nonce,
        "code_challenge": challenge.decode(), "code_challenge_method": "S256"}), status_code=303)
    cookie = jwt.encode({"state": state, "nonce": nonce, "verifier": verifier, "typ": "oidc",
                         "exp": int(time.time()) + 600}, auth.SECRET, algorithm="HS256")
    # Lax, because the provider sends the browser back from another site.
    response.set_cookie(STATE_COOKIE, cookie, max_age=600, httponly=True, samesite="lax",
                        path="/api/v1/auth/oidc", secure=os.getenv("COOKIE_SECURE") == "true")
    return response


@router.get("/callback")
async def callback(request: Request, code: str = "", state: str = "",
                   langgate_oidc: str | None = Cookie(None)):
    failed = RedirectResponse("/?sso_error=1", status_code=303)
    failed.delete_cookie(STATE_COOKIE, path="/api/v1/auth/oidc")
    if not enabled() or not code or not langgate_oidc:
        return failed
    try:
        saved = jwt.decode(langgate_oidc, auth.SECRET, algorithms=["HS256"])
        if saved.get("typ") != "oidc" or not secrets.compare_digest(saved["state"], state):
            raise ValueError("state does not match")
        provider = await discovery()
        token = await exchange(provider["token_endpoint"], code, saved["verifier"])
        key = await asyncio.to_thread(signing_key, provider["jwks_uri"], token)
        claims = jwt.decode(token, key, algorithms=["RS256", "ES256"],
                            audience=setting("CLIENT_ID"), issuer=provider["issuer"],
                            options={"require": ["exp", "aud", "iss", "nonce"]})
        if claims["nonce"] != saved["nonce"]:
            raise ValueError("nonce does not match")
        username = username_from(claims)
        # The provider's permanent ID. An email address can be given to someone else later.
        subject = hashlib.sha256(f"{claims['iss']}|{claims['sub']}".encode()).hexdigest()
    except (jwt.PyJWTError, httpx.HTTPError, KeyError, ValueError) as exc:
        log.warning("Single sign-on failed: %s", type(exc).__name__)
        return failed
    async with request.app.state.sessions() as db:
        with tenant.system():
            row = await db.get(Account, username)
    if not row or not row.active:
        log.warning("Single sign-on refused: no active account")
        return failed
    tenant.current.set(row.org_id)
    async with request.app.state.sessions() as db:
        # The first sign-in links the account; the condition stops two people linking at once.
        await db.execute(update(Account).where(Account.username == username,
                                               Account.sso_subject.is_(None))
                         .values(sso_subject=subject))
        await db.commit()
        linked = await db.scalar(select(Account.sso_subject).where(Account.username == username))
    if linked != subject:
        log.warning("Single sign-on refused: a different identity is linked to this account")
        return failed
    response = RedirectResponse("/", status_code=303)
    response.delete_cookie(STATE_COOKIE, path="/api/v1/auth/oidc")
    await auth.begin(request, response, auth.user_of(row), row.session_version)
    return response
