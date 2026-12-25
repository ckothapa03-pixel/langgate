from types import SimpleNamespace

import pytest

from app import notify, ratelimit
from test_api import APPROVER, client  # noqa: F401  (client is a fixture)


def sign_in(client, password):  # noqa: F811
    return client.post("/api/v1/auth/login", json={"username": "approver", "password": password})


def test_changing_your_own_password_ends_old_sessions(client):  # noqa: F811
    old = {"Authorization": f"Bearer {sign_in(client, 'langgate-dev').json()['access_token']}"}

    def change(current, new):
        return client.post("/api/v1/users/me/password", headers=old,
                           json={"current_password": current, "new_password": new})

    assert change("wrong", "a-new-long-password").status_code == 403
    assert change("langgate-dev", "short").status_code == 422
    fresh = change("langgate-dev", "a-new-long-password")
    assert fresh.status_code == 200 and fresh.json()["access_token"]
    assert client.get("/api/v1/requests", headers=old).status_code == 401
    assert sign_in(client, "langgate-dev").status_code == 401
    assert sign_in(client, "a-new-long-password").status_code == 200


def test_ai_requests_are_limited_per_user(monkeypatch):
    monkeypatch.setenv("AI_REQUESTS_PER_10_MINUTES", "2")
    monkeypatch.setattr(ratelimit, "_used", {})
    ratelimit.check_ai_limit("a")
    ratelimit.check_ai_limit("a")
    ratelimit.check_ai_limit("b")
    with pytest.raises(Exception, match="429"):
        ratelimit.check_ai_limit("a")


def test_email_uses_tls_before_the_password(monkeypatch):
    calls = []

    class Fake:
        def __init__(self, *args, **kwargs): pass
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def starttls(self, **kwargs): calls.append("tls")
        def login(self, *args): calls.append("login")
        def send_message(self, message): calls.append(message["Subject"])

    monkeypatch.setattr(notify.smtplib, "SMTP", Fake)
    monkeypatch.setenv("SMTP_HOST", "mail")
    monkeypatch.setenv("SMTP_USER", "me@example.com")
    monkeypatch.setenv("ALERT_EMAIL_TO", "you@example.com")
    assert notify.send_email("Refund\nwaiting")
    assert calls == ["tls", "login", "Refund waiting"]
