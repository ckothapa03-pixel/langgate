"""M0.4: say what really happened, and who says so."""
import pytest
from sqlalchemy import select

from app import actions
from app.db import HITLRequest
from app.runtime import refund_agent
from test_api import ADMIN, client, decide, start  # noqa: F401  (client is a fixture)
from test_intake_recovery import database
from test_orders_agents import action, agent

AGENT_URL = "/api/v1/agent/actions"


def get(client, rid):  # noqa: F811
    return client.get(f"/api/v1/requests/{rid}", headers=ADMIN).json()


def report(client):  # noqa: F811
    return client.get("/api/v1/reports", headers=ADMIN).json()


def refused(monkeypatch, error):
    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(actions, "execute", fail)


def approved_agent_action(client):  # noqa: F811
    mine = agent(client)
    rid = client.post(AGENT_URL, headers=mine, json=action()).json()["request_id"]
    assert decide(client, rid, "APPROVE").status_code == 200
    return mine, rid


def seen(client, mine):  # noqa: F811
    return client.get(f"{AGENT_URL}/t-1", headers=mine).json()


def test_with_no_action_service_nothing_counts_as_executed(client):  # noqa: F811
    rid = start(client)
    answer = decide(client, rid, "APPROVE").json()
    assert "simulated, nothing was sent" in answer["result_message"]
    assert get(client, rid)["execution_status"] == "SIMULATED"
    numbers = report(client)
    assert numbers["executed"] == 0 and numbers["outcomes"]["simulated"] == 1


def test_a_service_reference_counts_as_confirmed(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(actions, "execute", lambda *a, **k: "PAY-1")
    rid = start(client)
    assert "simulated" not in decide(client, rid, "APPROVE").json()["result_message"]
    row = get(client, rid)
    assert (row["execution_status"], row["outcome_source"]) == ("DONE", "service")
    assert report(client)["executed"] == 1
    assert report(client)["outcomes"]["confirmed_by_service"] == 1


@pytest.mark.parametrize("succeeded", [True, False])
def test_a_reported_action_is_not_handed_out_again(client, succeeded):  # noqa: F811
    mine, rid = approved_agent_action(client)
    before = seen(client, mine)
    assert before["may_execute"] and before["args"] and before["outcome_source"] is None
    done = {"succeeded": succeeded, "reference": "CPN-1"}
    assert client.post(f"{AGENT_URL}/t-1/done", headers=mine, json=done).status_code == 200
    after = seen(client, mine)
    assert after["status"] == "APPROVED" and after["outcome_source"] == "agent"
    assert after["may_execute"] is False and after["args"] is None
    numbers = report(client)
    assert numbers["outcomes"]["reported_by_agent"] == int(succeeded)
    assert numbers["outcomes"]["confirmed_by_service"] == 0
    assert numbers["failed"] == int(not succeeded)


def test_an_admin_confirmation_does_not_send_the_agent_again(client, monkeypatch):  # noqa: F811
    real = refund_agent.HITLDecision

    class Broken:
        @staticmethod
        def model_validate(value):
            raise RuntimeError("stopped while recording the approval")

    monkeypatch.setattr(refund_agent, "HITLDecision", Broken)
    mine = agent(client)
    rid = client.post(AGENT_URL, headers=mine, json=action()).json()["request_id"]
    assert decide(client, rid, "APPROVE").status_code == 500
    monkeypatch.setattr(refund_agent, "HITLDecision", real)
    assert seen(client, mine)["may_execute"] is False
    r = client.post(f"/api/v1/requests/{rid}/resolve", headers=ADMIN, json={
        "outcome": "DONE", "reason": "checked by hand", "reference": "TICKET-9"})
    assert r.status_code == 200, r.text
    row = get(client, rid)
    assert (row["execution_status"], row["outcome_source"]) == ("DONE", "admin")
    assert seen(client, mine)["may_execute"] is False and seen(client, mine)["args"] is None
    late = client.post(f"{AGENT_URL}/t-1/done", headers=mine, json={"succeeded": False})
    assert late.status_code == 409
    assert get(client, rid)["execution_status"] == "DONE"
    assert report(client)["outcomes"]["confirmed_by_admin"] == 1


@pytest.mark.parametrize("error, status, counted", [
    (actions.ActionError("no answer"), "UNKNOWN", "unknown_now"),
    (actions.ActionUnreachable("no connection"), "DEAD_LETTER", "exhausted_now"),
], ids=["unknown", "gave up"])
def test_unknown_and_exhausted_are_counted_apart(client, monkeypatch, error, status, counted):  # noqa: F811
    monkeypatch.setenv("EXEC_MAX_ATTEMPTS", "1")
    refused(monkeypatch, error)
    rid = start(client)
    assert decide(client, rid, "APPROVE").status_code == 502
    row = get(client, rid)
    assert row["execution_status"] == status and row["retry"]["by"] == "admin"
    numbers = report(client)
    assert numbers[counted] == 1
    assert numbers["unknown_now"] + numbers["exhausted_now"] == 1
    assert numbers["executed"] == 0
    listed = client.get("/api/v1/requests?status=UNKNOWN", headers=ADMIN).json()
    assert listed[0]["retry"] == row["retry"]


def test_retry_eligibility_is_stated_for_every_outcome(client, monkeypatch):  # noqa: F811
    waiting = start(client)
    assert get(client, waiting)["retry"]["by"] == "none"
    refused(monkeypatch, actions.ActionUnreachable("no connection"))
    assert decide(client, waiting, "APPROVE").status_code == 502
    assert get(client, waiting)["retry"]["by"] == "automatic"

    async def drop(db):
        row = await db.scalar(select(HITLRequest).where(HITLRequest.id == waiting))
        row.status, row.execution_status = "FAILED", "FAILED"

    database(client, drop)
    assert get(client, waiting)["retry"]["by"] == "none"


def attempts(client, rid):  # noqa: F811
    return [t["outcome"] for t in client.get(f"/api/v1/requests/{rid}/attempts", headers=ADMIN).json()]


def test_a_simulated_attempt_is_not_listed_as_done(client):  # noqa: F811
    rid = start(client)
    decide(client, rid, "APPROVE")
    assert attempts(client, rid) == ["SIMULATED"]


def test_giving_up_is_not_listed_as_unknown(client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("EXEC_MAX_ATTEMPTS", "1")
    refused(monkeypatch, actions.ActionUnreachable("no connection"))
    rid = start(client)
    decide(client, rid, "APPROVE")
    assert attempts(client, rid) == ["EXHAUSTED"]
    graph = client.get(f"/api/v1/requests/{rid}/graph", headers=ADMIN).json()
    assert "Not run" in str(graph["nodes"][-1])


def test_an_admin_settled_action_is_never_offered_whatever_its_status_says(client):  # noqa: F811
    mine, rid = approved_agent_action(client)

    async def leftover(db):
        row = await db.scalar(select(HITLRequest).where(HITLRequest.id == rid))
        row.outcome_source = "admin"  # with the old "waiting for agent" status still on it

    database(client, leftover)
    assert seen(client, mine)["may_execute"] is False and seen(client, mine)["args"] is None
