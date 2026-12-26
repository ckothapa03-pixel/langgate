from fastapi.testclient import TestClient

from app import auth
from test_api import client  # noqa: F401  (fixture)


def sign_in(client, password, username="auditor"):  # noqa: F811
    return client.post("/api/v1/auth/login", json={"username": username, "password": password})


def test_too_many_wrong_passwords_locks_that_user_only(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(auth, "_attempts", {})
    monkeypatch.delenv("REDIS_URL", raising=False)  # these test the in-memory limit
    for _ in range(5):
        assert sign_in(client, "nope").status_code == 401
    blocked = sign_in(client, "langgate-dev")  # even the right password has to wait
    assert blocked.status_code == 429 and int(blocked.headers["Retry-After"]) > 0
    assert sign_in(client, "langgate-dev", "approver").status_code == 200

    monkeypatch.setattr(auth, "LOCKOUT_SECONDS", 0)
    assert sign_in(client, "langgate-dev").status_code == 200


def test_correct_password_resets_the_count(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(auth, "_attempts", {})
    monkeypatch.delenv("REDIS_URL", raising=False)  # these test the in-memory limit
    for _ in range(3):
        for _ in range(4):
            sign_in(client, "nope")
        assert sign_in(client, "langgate-dev").status_code == 200


def test_changing_the_address_does_not_get_more_guesses(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(auth, "_attempts", {})
    monkeypatch.delenv("REDIS_URL", raising=False)

    def guess(n, password="nope", username="auditor"):
        other = TestClient(client.app, client=(f"10.0.0.{n}", 1000))
        return other.post("/api/v1/auth/login",
                          json={"username": username, "password": password}).status_code

    assert [guess(n) for n in range(auth.MAX_ACCOUNT_ATTEMPTS)] == [401] * 20
    assert guess(100) == 429
    assert guess(101, "langgate-dev") == 429
    assert guess(102, "langgate-dev", "approver") == 200
