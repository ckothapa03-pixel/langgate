import httpx
import pytest

from app import actions
from test_api import ADMIN, client, decide, start  # noqa: F401  (client is a fixture)


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    monkeypatch.setenv("ACTION_URL", "http://pay")
    monkeypatch.setenv("ACTION_SECRET", "s")
    monkeypatch.setattr(actions.time, "sleep", lambda _: None)


def run(replies):
    seen = []

    def handler(request):
        seen.append(request)
        reply = replies[min(len(seen), len(replies)) - 1]
        return httpx.Response(reply, json={"reference": "R1"})

    return seen, lambda: actions.execute("issue_refund", {"a": 1}, "k1",
                                         transport=httpx.MockTransport(handler))


def test_retries_reuse_the_same_key():
    seen, call = run([500, 200])
    assert call() == "R1"
    assert [r.headers["Idempotency-Key"] for r in seen] == ["k1", "k1"]


def test_a_refusal_is_not_retried_and_outages_give_up():
    for replies, calls in (([400], 1), ([503], 3)):
        seen, call = run(replies)
        with pytest.raises(actions.ActionError):
            call()
        assert len(seen) == calls


def test_a_failed_action_is_reported_and_never_shown_as_done(client, monkeypatch):  # noqa: F811
    def fail(*args, **kwargs):
        raise actions.ActionError("The action service did not confirm.")

    rid = start(client)
    monkeypatch.setattr(actions, "execute", fail)
    r = decide(client, rid, "APPROVE")
    assert r.status_code == 502 and "did not confirm" in r.text
    assert client.get(f"/api/v1/requests/{rid}", headers=ADMIN).json()["status"] == "UNKNOWN"  # not proof that it failed


def test_health_endpoints(client):  # noqa: F811
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200
