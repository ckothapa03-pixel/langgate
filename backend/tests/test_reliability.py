import asyncio

from app import actions, execution
from test_api import ADMIN, APPROVER, bearer, client, decide, start  # noqa: F401
from test_orders_agents import action, agent  # noqa: F401


def get(client, rid):
    return client.get(f"/api/v1/requests/{rid}", headers=ADMIN).json()


def tries(client, rid):
    return client.get(f"/api/v1/requests/{rid}/attempts", headers=ADMIN).json()


def switch(client, on, headers=ADMIN):
    return client.post("/api/v1/emergency-stop", headers=headers,
                       json={"enabled": on, "reason": "Suspicious activity"})


def test_each_try_is_kept_and_done_is_separate_from_approved(client, monkeypatch):  # noqa: F811
    def fail(*args, **kwargs):
        raise actions.ActionError("The action service did not confirm.")

    rid = start(client)
    assert get(client, rid)["execution_status"] == "NOT_RUN" and tries(client, rid) == []
    monkeypatch.setattr(actions, "execute", fail)
    assert decide(client, rid, "APPROVE").status_code == 502
    assert get(client, rid)["execution_status"] == "UNKNOWN"
    assert [t["outcome"] for t in tries(client, rid)] == ["UNKNOWN"]

    monkeypatch.setattr(actions, "execute", lambda *args, **kwargs: "TXN-1")
    r = client.post(f"/api/v1/requests/{rid}/resolve", headers=ADMIN,
                    json={"outcome": "RETRY", "reason": "Service is back"})
    assert r.status_code == 200, r.text
    assert get(client, rid)["execution_status"] == "DONE"
    assert [t["outcome"] for t in tries(client, rid)] == ["UNKNOWN", "DONE"]
    assert all(t["finished_at"] for t in tries(client, rid))


def test_a_rejection_runs_nothing(client):  # noqa: F811
    rid = start(client)
    assert decide(client, rid, "REJECT", reason="Not covered").status_code == 200
    assert get(client, rid)["execution_status"] == "NOT_RUN" and tries(client, rid) == []


def test_emergency_stop_blocks_approval_but_not_rejection(client):  # noqa: F811
    assert switch(client, True, APPROVER).status_code == 403
    rid, other = start(client), start(client)
    assert switch(client, True).json()["enabled"]
    assert client.get("/api/v1/emergency-stop", headers=bearer("operator")).json()["changed_by"]
    r = decide(client, rid, "APPROVE")
    assert r.status_code == 409 and "Emergency stop" in r.text
    assert get(client, rid)["status"] == "PENDING"
    assert decide(client, other, "REJECT", reason="Stopping").status_code == 200
    assert not switch(client, False).json()["enabled"]
    assert decide(client, rid, "APPROVE").status_code == 200
    events = [e["event_type"] for e in client.get("/api/v1/audit-logs", headers=ADMIN).json()]
    assert "STOP_ON" in events and "STOP_OFF" in events
    assert client.get("/api/v1/audit-logs/verify", headers=ADMIN).json()["valid"]


def test_a_stop_that_lands_after_approval_still_prevents_the_run(client, monkeypatch):  # noqa: F811
    called = []
    monkeypatch.setattr(actions, "execute", lambda *a, **k: called.append(a) or "R")

    async def on(sessions):
        return True

    rid = start(client)
    real = execution.run

    async def stopped_in_between(state, request_id):
        monkeypatch.setattr(execution.stop, "active", on)
        return await real(state, request_id)

    monkeypatch.setattr(execution, "run", stopped_in_between)
    r = decide(client, rid, "APPROVE")
    assert r.status_code == 502 and "not run" in r.text
    row = get(client, rid)
    assert (row["status"], row["execution_status"], called) == ("FAILED", "FAILED", [])


def test_an_agent_gets_nothing_while_stopped_and_can_repeat_its_report(client):  # noqa: F811
    mine = agent(client)
    made = client.post("/api/v1/agent/actions", headers=mine, json=action()).json()
    rid, url = made["request_id"], "/api/v1/agent/actions/t-1"
    assert decide(client, rid, "APPROVE").status_code == 200
    assert get(client, rid)["execution_status"] == "WAITING_FOR_AGENT"

    switch(client, True)
    seen = client.get(url, headers=mine).json()
    assert (seen["status"], seen["args"]) == ("STOPPED", None)
    assert client.post("/api/v1/agent/actions", headers=mine,
                       json=action(external_id="t-2")).status_code == 423
    assert client.post("/api/v1/agent/actions", headers=mine, json=action()).status_code == 200
    switch(client, False)
    assert client.get(url, headers=mine).json()["status"] == "APPROVED"

    done = {"succeeded": True, "reference": "TX-1"}
    first = client.post(f"{url}/done", headers=mine, json=done)
    again = client.post(f"{url}/done", headers=mine, json=done)
    assert (first.status_code, first.json()["repeat"]) == (200, False)
    assert (again.status_code, again.json()["repeat"]) == (200, True)
    other = client.post(f"{url}/done", headers=mine, json={"succeeded": False})
    assert other.status_code == 409
    assert get(client, rid)["execution_status"] == "DONE"
    assert [t["outcome"] for t in tries(client, rid)] == ["DONE"]
