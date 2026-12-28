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


def test_retries_only_when_nothing_was_sent():
    seen = []

    def handler(request):
        seen.append(request)
        if len(seen) == 1:
            raise httpx.ConnectError("refused", request=request)
        return httpx.Response(200, json={"reference": "R1"})

    assert actions.execute("issue_refund", {"a": 1}, "k1",
                           transport=httpx.MockTransport(handler)) == "R1"
    assert [r.headers["Idempotency-Key"] for r in seen] == ["k1", "k1"]


def test_a_doubtful_answer_is_never_sent_twice():
    for reply in (400, 409, 500, 503):
        seen, call = run([reply, 200])
        with pytest.raises(actions.ActionError) as error:
            call()
        assert len(seen) == 1
        assert isinstance(error.value, actions.ActionRefused) is (reply == 400)

    def slow(request):
        seen.append(request)
        raise httpx.ReadTimeout("slow", request=request)

    seen.clear()
    with pytest.raises(actions.ActionError):
        actions.execute("issue_refund", {"a": 1}, "k1", transport=httpx.MockTransport(slow))
    assert len(seen) == 1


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
