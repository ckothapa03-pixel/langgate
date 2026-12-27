import pytest
from fastapi.testclient import TestClient

from app import settings
from app.main import create_app

SAFE = {"APP_ENV": "production", "JWT_SECRET_KEY": "x" * 40, "COOKIE_SECURE": "true",
        "DATABASE_URL": "postgresql+psycopg://u:Str0ngPass@db/lg", "WEBHOOK_SECRET": "mine",
        "ACTION_URL": "https://pay.example.com",
        "ORDER_SERVICE_URL": "https://orders.example.com", "ACTION_SECRET": "y" * 40, "MFA_KEY": "z" * 40}


def use(monkeypatch, **changes):
    for key, value in {**SAFE, **changes}.items():
        monkeypatch.setenv(key, value)


def test_safe_settings_pass(monkeypatch):
    use(monkeypatch)
    settings.check_environment()


@pytest.mark.parametrize("key,value", [
    ("JWT_SECRET_KEY", "short"), ("COOKIE_SECURE", "false"), ("WEBHOOK_SECRET", "local-webhook-secret"),
    ("DATABASE_URL", ""), ("ACTION_URL", ""), ("ACTION_URL", "http://actions:9100"),
    ("ORDER_SERVICE_URL", ""), ("ORDER_SERVICE_URL", "http://actions:9100"),
    ("ACTION_SECRET", "short"), ("DATABASE_URL", "postgresql+psycopg://langgate:langgate_pass@db/lg")])
def test_unsafe_settings_stop_the_server(monkeypatch, key, value):
    use(monkeypatch, **{key: value})
    with pytest.raises(RuntimeError, match="Not safe to start"):
        settings.check_environment()


def start_app(tmp_path):
    with TestClient(create_app(str(tmp_path))) as c:
        return c.post("/api/v1/auth/login",
                      json={"username": "admin", "password": "a-long-admin-password"}).status_code


def test_production_creates_only_an_admin_and_rejects_starter_accounts(monkeypatch, tmp_path):
    # The database stays SQLite here; only the account rules are under test.
    monkeypatch.setattr(settings, "check_environment", lambda: None)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("ADMIN_PASSWORD", "")
    (tmp_path / "a").mkdir()
    with pytest.raises(RuntimeError, match="ADMIN_PASSWORD"):
        start_app(tmp_path / "a")
    monkeypatch.setenv("ADMIN_PASSWORD", "a-long-admin-password")
    assert start_app(tmp_path / "a") == 200

    (tmp_path / "b").mkdir()
    monkeypatch.setenv("APP_ENV", "development")
    start_app(tmp_path / "b")  # creates the starter users
    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(RuntimeError, match="starter password"):
        start_app(tmp_path / "b")
