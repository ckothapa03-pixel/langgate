"""Google and GitHub sign-in reach only an existing account with a verified email."""
from urllib.parse import parse_qs, urlparse

import pytest

from app import social
from test_api import bearer, client  # noqa: F401
from test_tenants import mail, setup, sign_up  # noqa: F401

PATH = "/api/v1/auth/social"


@pytest.fixture
def github(monkeypatch):
    """GitHub itself is replaced: it reports whatever this holds."""
    person = {"id": 7, "email": "owner@acme.test", "verified": True}
    monkeypatch.setenv("GITHUB_CLIENT_ID", "id")
    monkeypatch.setenv("GITHUB_CLIENT_SECRET", "secret")

    async def exchange(provider, code, verifier):
        return {"access_token": "t"}

    async def get(path, token):
        if path == "/user":
            return {"id": person["id"], "name": "Owner"}
        return [{"email": person["email"], "primary": True, "verified": person["verified"]}]

    monkeypatch.setattr(social, "exchange", exchange)
    monkeypatch.setattr(social, "github_get", get)
    return person


def go(client, state=None):  # noqa: F811
    client.cookies.clear()
    start = client.get(f"{PATH}/github/login", follow_redirects=False)
    sent = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
    r = client.get(f"{PATH}/github/callback", params={"code": "c", "state": state or sent},
                   follow_redirects=False)
    return r.headers["location"], "langgate_refresh" in r.headers.get("set-cookie", "")


def test_off_until_set_up(client):  # noqa: F811
    assert client.get(PATH).json() == {"google": False, "github": False}
    assert client.get(f"{PATH}/google/login", follow_redirects=False).status_code == 404


def test_an_unknown_address_registers_only_when_sign_up_is_open(client, mail, github, monkeypatch):  # noqa: F811
    monkeypatch.delenv("ALLOW_SIGNUP")
    assert go(client) == ("/?sso_error=no_account", False)
    monkeypatch.setenv("ALLOW_SIGNUP", "true")
    where, signed_in = go(client)
    assert where.startswith("/verify#token=") and not signed_in
    token = where.split("=", 1)[1]
    assert client.post("/api/v1/auth/verify", json=setup(token, "Acme")).status_code == 201
    assert go(client) == ("/", True)  # the same GitHub account signs in afterwards


def test_an_existing_account_needs_the_same_verified_identity(client, mail, github):  # noqa: F811
    sign_up(client, mail, "owner@acme.test", "Acme")
    assert go(client, state="forged") == ("/?sso_error=1", False)
    github["verified"] = False
    assert go(client) == ("/?sso_error=1", False)
    github["verified"] = True
    assert go(client) == ("/", True)
    github["id"] = 8  # the address now belongs to another GitHub account
    assert go(client) == ("/?sso_error=1", False)
