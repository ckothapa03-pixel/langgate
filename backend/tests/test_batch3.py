import logging
import time
from urllib.parse import parse_qs, urlparse

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app import redact, settings, sso
from test_api import ADMIN, client  # noqa: F401  (client is a fixture)

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
ISSUER = "https://id.example.com"


@pytest.fixture
def provider(monkeypatch):
    for name, value in {"ISSUER": ISSUER, "CLIENT_ID": "lg", "CLIENT_SECRET": "s",
                        "REDIRECT_URI": "http://testserver/api/v1/auth/oidc/callback"}.items():
        monkeypatch.setenv(f"OIDC_{name}", value)
    claims = {"sub": "idp-1", "email": "Asha@example.com", "email_verified": True, "aud": "lg", "iss": ISSUER}

    async def discovery():
        return {"issuer": ISSUER, "authorization_endpoint": ISSUER + "/auth",
                "token_endpoint": ISSUER + "/token", "jwks_uri": ISSUER + "/keys"}

    async def exchange(endpoint, code, verifier):
        return jwt.encode({"exp": int(time.time()) + 60, **claims}, KEY, algorithm="RS256")

    monkeypatch.setattr(sso, "discovery", discovery)
    monkeypatch.setattr(sso, "exchange", exchange)
    monkeypatch.setattr(sso, "signing_key", lambda uri, token: KEY.public_key())
    return claims


def sign_in(client, claims, **overrides):  # noqa: F811
    client.cookies.clear()
    start = client.get("/api/v1/auth/oidc/login", follow_redirects=False)
    query = parse_qs(urlparse(start.headers["location"]).query)
    assert query["code_challenge_method"] == ["S256"]
    claims["nonce"] = query["nonce"][0]
    claims.update(overrides)
    done = client.get("/api/v1/auth/oidc/callback", follow_redirects=False,
                      params={"code": "c", "state": query["state"][0]})
    return done.headers["location"]


def add_user(client):  # noqa: F811
    r = client.post("/api/v1/users", headers=ADMIN, json={
        "username": "asha@example.com", "password": "unused-password-1", "role": "APPROVER"})
    assert r.status_code == 201, r.text


def test_only_accounts_an_admin_added_can_sign_in(client, provider):  # noqa: F811
    assert sign_in(client, provider) == "/?sso_error=1"
    add_user(client)
    assert sign_in(client, provider) == "/"
    assert client.post("/api/v1/auth/refresh").json()["user"]["role"] == "APPROVER"


def test_a_reused_email_cannot_take_over_the_account(client, provider):  # noqa: F811
    add_user(client)
    assert sign_in(client, provider) == "/"
    assert sign_in(client, provider, sub="someone-else") == "/?sso_error=1"
    client.patch("/api/v1/users/asha@example.com", headers=ADMIN, json={"reset_sso": True})
    assert sign_in(client, provider, sub="someone-else") == "/"


@pytest.mark.parametrize("bad", [{"email_verified": False}, {"aud": "another-app"},
                                 {"iss": "https://evil.test"}, {"nonce": "replayed"},
                                 {"exp": 1}])
def test_bad_tokens_are_refused(client, provider, bad):  # noqa: F811
    add_user(client)
    assert sign_in(client, provider, **bad) == "/?sso_error=1"


def test_a_callback_without_the_right_state_is_refused(client, provider):  # noqa: F811
    client.get("/api/v1/auth/oidc/login", follow_redirects=False)
    r = client.get("/api/v1/auth/oidc/callback?code=c&state=guess", follow_redirects=False)
    assert r.headers["location"] == "/?sso_error=1"


def test_logs_are_redacted_but_ids_are_kept():
    record = logging.LogRecord("x", 20, "", 0, "%s %s %s", (
        "10.0.0.12:5000", "call 9876543210 or 123-45-6789 at ravi@okaxis",
        "8f14e45f-ceea-467f-a801-0123456789ab"), None)
    redact.RedactLogs().filter(record)
    text = record.getMessage()
    assert "9876543210" not in text and "123-45-6789" not in text and "ravi@okaxis" not in text
    assert "10.0.0.12:5000" in text and "8f14e45f-ceea-467f-a801-0123456789ab" in text


def test_cors_never_allows_everyone(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "https://a.example.com/, https://b.example.com")
    assert settings.cors_origins() == ["https://a.example.com", "https://b.example.com"]
    monkeypatch.setenv("CORS_ORIGINS", "*")
    with pytest.raises(RuntimeError):
        settings.cors_origins()
