import asyncio
import time

import httpx
import pytest

from conftest import in_first_organization
from app import actions, auth, execution, filesecrets, secretbox
from app.db import Account
from test_api import ADMIN, APPROVER, client, decide, start  # noqa: F401
from test_orders_agents import agent as new_agent
from test_reliability import get, switch, tries


def unreachable(*args, **kwargs):
    raise actions.ActionUnreachable("The action service could not be reached, so nothing was sent.")


def timed_out(*args, **kwargs):
    raise actions.ActionError("The action service did not confirm.")


def accepted(*args, **kwargs):
    return "TXN-1"  # a service that did it and said so


def later(client, monkeypatch, work=execution.retry_due):  # noqa: F811
    """Run the background step as if the waiting time had passed."""
    real = time.time
    with monkeypatch.context() as m:
        m.setattr(execution.time, "time", lambda: real() + 7200)
        client.portal.call(work, client.app.state)


def resolve(client, rid, outcome):  # noqa: F811
    return client.post(f"/api/v1/requests/{rid}/resolve", headers=ADMIN,
                       json={"outcome": outcome, "reason": "Checked"})


def test_delay_doubles_and_stops_at_an_hour():
    assert [execution.retry_delay(n) for n in (1, 2, 3, 20)] == [30, 60, 120, 3600]


def test_unreachable_service_is_tried_again_by_itself(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(actions, "execute", unreachable)
    rid = start(client)
    r = decide(client, rid, "APPROVE")
    assert r.status_code == 502 and "try again in 30 seconds" in r.text
    assert (get(client, rid)["status"], get(client, rid)["execution_status"]) == ("RESUMING", "RETRY_SCHEDULED")
    client.portal.call(execution.retry_due, client.app.state)  # too early: nothing happens
    assert len(tries(client, rid)) == 1
    monkeypatch.setattr(actions, "execute", accepted)
    later(client, monkeypatch)
    assert (get(client, rid)["status"], get(client, rid)["execution_status"]) == ("APPROVED", "DONE")
    assert [t["outcome"] for t in tries(client, rid)] == ["NOT_DONE", "DONE"]


def test_after_the_last_try_it_waits_in_the_dead_letter_queue(client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("EXEC_MAX_ATTEMPTS", "2")
    monkeypatch.setattr(actions, "execute", unreachable)
    rid = start(client)
    decide(client, rid, "APPROVE")
    later(client, monkeypatch)
    assert (get(client, rid)["status"], get(client, rid)["execution_status"]) == ("UNKNOWN", "DEAD_LETTER")
    later(client, monkeypatch)
    assert len(tries(client, rid)) == 2  # left alone from here on
    monkeypatch.setattr(actions, "execute", accepted)
    assert resolve(client, rid, "RETRY").status_code == 200
    assert get(client, rid)["execution_status"] == "DONE"


def test_no_automatic_retry_once_it_may_have_run(client, monkeypatch):  # noqa: F811
    rid = start(client)
    monkeypatch.setattr(actions, "execute", timed_out)
    decide(client, rid, "APPROVE")
    monkeypatch.setattr(actions, "execute", unreachable)
    assert resolve(client, rid, "RETRY").status_code == 502
    assert (get(client, rid)["status"], get(client, rid)["execution_status"]) == ("UNKNOWN", "UNKNOWN")


def test_emergency_stop_holds_retries_and_an_admin_can_call_one_off(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(actions, "execute", unreachable)
    rid = start(client)
    decide(client, rid, "APPROVE")
    switch(client, True)
    later(client, monkeypatch)
    assert len(tries(client, rid)) == 1
    assert resolve(client, rid, "DONE").status_code in (409, 422)
    assert resolve(client, rid, "NOT_DONE").status_code == 200
    assert get(client, rid)["status"] == "FAILED"
    switch(client, False)
    later(client, monkeypatch)
    assert len(tries(client, rid)) == 1


def test_recovery_leaves_a_scheduled_retry_alone(client, monkeypatch):  # noqa: F811
    from app import recovery
    monkeypatch.setattr(actions, "execute", unreachable)
    rid = start(client)
    decide(client, rid, "APPROVE")

    async def sweep(state):
        await recovery.sweep(state, {}, stuck_after=0)

    client.portal.call(sweep, client.app.state)
    assert get(client, rid)["execution_status"] == "RETRY_SCHEDULED"


def test_the_service_can_confirm_an_unknown_outcome(client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("ACTION_URL", "http://pay")
    monkeypatch.setenv("ACTION_STATUS_CHECK", "true")
    monkeypatch.setattr(actions, "execute", timed_out)
    rid = start(client)
    decide(client, rid, "APPROVE")
    monkeypatch.setattr(actions, "lookup", lambda key: None)
    client.portal.call(execution.reconcile, client.app.state)
    assert get(client, rid)["status"] == "UNKNOWN"  # not knowing is not the same as not done
    monkeypatch.setattr(actions, "lookup", lambda key: "TXN-9")
    client.portal.call(execution.reconcile, client.app.state)
    assert (get(client, rid)["status"], get(client, rid)["execution_status"]) == ("APPROVED", "DONE")


def test_only_a_clear_done_answer_counts(monkeypatch):
    monkeypatch.setenv("ACTION_URL", "http://pay")

    def ask(status, body):
        return actions.lookup("thr_1:issue_refund", transport=httpx.MockTransport(
            lambda request: httpx.Response(status, json=body)))

    assert ask(200, {"state": "DONE", "reference": "R1"}) == "R1"
    for status, body in ((200, {"state": "DONE"}), (200, {"state": "NOT_FOUND"}),
                         (404, {}), (500, {}), (200, ["DONE"])):
        assert ask(status, body) is None


def test_agent_key_expiry_and_allowed_tools(client, monkeypatch):  # noqa: F811
    from app import agents
    agent = new_agent(client)
    name = client.get("/api/v1/agents", headers=ADMIN).json()[0]["name"]

    def limits(body, headers=ADMIN):
        return client.put(f"/api/v1/agents/{name}/limits", headers=headers, json=body)

    def send(tool="issue_credit", ref="a1"):
        return client.post("/api/v1/agent/actions", headers=agent, json={
            "external_id": ref, "tool_name": tool, "summary": "Credit a customer", "args": {"amount": 5}})

    assert limits({}, APPROVER).status_code == 403
    assert limits({"tools": ["issue_credit"], "expires_in_days": 1}).status_code == 204
    assert send().status_code == 201
    assert send("delete_account", "a2").status_code == 403
    assert client.get("/api/v1/agents", headers=ADMIN).json()[0]["tools"] == ["issue_credit"]
    real = time.time
    with monkeypatch.context() as m:
        m.setattr(agents.time, "time", lambda: real() + 2 * 86400)
        assert send(ref="a3").status_code == 401


def test_mfa_secrets_are_encrypted_and_the_key_can_change(client, monkeypatch):  # noqa: F811
    @in_first_organization
    async def save(sessions, value=None):
        async with sessions() as db:
            row = await db.get(Account, "admin")
            if value:
                row.totp_secret = value
                await db.commit()
            return row.totp_secret

    sessions = client.app.state.sessions
    client.portal.call(save, sessions, "PLAINSECRET")  # as saved before encryption existed
    monkeypatch.setenv("MFA_KEY", "a" * 40)
    assert client.portal.call(secretbox.upgrade_stored, sessions) == 1
    first = client.portal.call(save, sessions)
    assert first.startswith("enc:") and secretbox.decrypt(first) == "PLAINSECRET"
    monkeypatch.setenv("MFA_KEY", "b" * 40)
    monkeypatch.setenv("MFA_KEY_OLD", "a" * 40)
    assert client.portal.call(secretbox.upgrade_stored, sessions) == 1
    monkeypatch.delenv("MFA_KEY_OLD")
    assert secretbox.decrypt(client.portal.call(save, sessions)) == "PLAINSECRET"
    assert client.portal.call(secretbox.upgrade_stored, sessions) == 0


def test_tokens_signed_with_the_previous_key_still_work(monkeypatch):
    token = auth.make_token("admin", "access", 60)
    monkeypatch.setattr(auth, "SECRET", "n" * 48)
    with pytest.raises(Exception):
        auth.decode(token, "access")
    monkeypatch.setenv("JWT_SECRET_KEY_OLD", _old)
    assert auth.decode(token, "access")["sub"] == "admin"


_old = auth.SECRET


def test_rate_limit_can_fail_closed(monkeypatch):
    from app import ratelimit
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")
    asyncio.run(ratelimit.shared_limit("k", 5, 60))  # open by default
    monkeypatch.setenv("RATE_LIMIT_FAIL_CLOSED", "true")
    with pytest.raises(Exception) as error:
        asyncio.run(ratelimit.shared_limit("k", 5, 60))
    assert error.value.status_code == 503


def test_secrets_from_files(tmp_path, monkeypatch):
    path = tmp_path / "secret"
    path.write_text("from-a-file\n")
    monkeypatch.setenv("ACTION_SECRET_FILE", str(path))
    monkeypatch.setenv("ACTION_SECRET", "")
    filesecrets.load()
    import os
    assert os.environ["ACTION_SECRET"] == "from-a-file"
    with pytest.raises(RuntimeError):
        filesecrets.load()  # both set


def test_the_track_does_not_show_a_rejected_request_as_finished(client):  # noqa: F811
    rid = start(client)
    decide(client, rid, "REJECT", reason="No")
    nodes = client.get(f"/api/v1/requests/{rid}/graph", headers=ADMIN).json()["nodes"]
    assert {n["id"]: n["state"] for n in nodes}["__end__"] == "rejected"


@pytest.mark.parametrize("status, action, gate, end", [
    ("PENDING", "NOT_RUN", "Waiting", "Not yet"),
    ("APPROVED", "DONE", "Approved", "Done"),
    ("EDITED", "DONE", "Approved with changes", "Done"),
    ("APPROVED", "WAITING_FOR_AGENT", "Approved", "Waiting for agent"),
    ("APPROVED", "FAILED", "Approved", "Failed"),
    ("FAILED", "FAILED", "Approved", "Failed"),
    ("UNKNOWN", "UNKNOWN", "Approved", "Not confirmed"),
    ("UNKNOWN", "DEAD_LETTER", "Approved", "Not run"),
    ("RESUMING", "RETRY_SCHEDULED", "Approved", "Will retry"),
    ("RESUMING", "NOT_RUN", "Being recorded", "Not yet"),
    ("REJECTED", "NOT_RUN", "Rejected", "Not run"),
    ("EXPIRED", "NOT_RUN", "Expired", "Not run"),
])
def test_the_track_shows_the_decision_and_then_the_action(status, action, gate, end):
    from types import SimpleNamespace
    from app.main import track_ends
    shown = track_ends(SimpleNamespace(status=status, execution_status=action))
    assert (shown[0][1], shown[1][1]) == (gate, end)
