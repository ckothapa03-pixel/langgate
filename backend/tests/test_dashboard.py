"""The endpoints behind the dashboard screens: sessions, members, policies, agents, totals."""
from app import accounts

from test_api import ADMIN, APPROVER, bearer, client, decide, start  # noqa: F401

PASSWORD = "langgate-dev"
RULES = "/api/v1/policies/issue_refund"


def sign_in(client, username="admin"):
    r = client.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_sessions_are_listed_and_one_can_be_ended(client):  # noqa: F811
    first, second = sign_in(client), sign_in(client)
    listed = client.get("/api/v1/users/me/sessions", headers=second).json()
    assert len(listed) == 2 and [s["current"] for s in listed].count(True) == 1
    other = next(s["id"] for s in listed if not s["current"])
    # Someone else cannot end it.
    someone = sign_in(client, "approver")
    assert client.delete(f"/api/v1/users/me/sessions/{other}", headers=someone).status_code == 404
    assert client.delete(f"/api/v1/users/me/sessions/{other}", headers=second).status_code == 204
    assert client.get("/api/v1/requests", headers=first).status_code == 401
    assert client.get("/api/v1/requests", headers=second).status_code == 200


def test_profile_name(client):  # noqa: F811
    r = client.patch("/api/v1/users/me", headers=APPROVER, json={"full_name": " Asha K "})
    assert r.json()["full_name"] == "Asha K" and r.json()["role"] == "APPROVER"
    assert client.patch("/api/v1/users/me", headers=APPROVER, json={"full_name": "  "}).status_code == 422


def test_invitations_resend_and_revoke(client, monkeypatch):  # noqa: F811
    links = []

    async def capture(email, subject, path, token, lasts="24 hours"):
        links.append(token)

    monkeypatch.setattr(accounts, "send_link", capture)
    for email in ("a@example.com", "b@example.com"):
        client.post("/api/v1/invitations", headers=ADMIN, json={"email": email, "role": "APPROVER"})
    assert client.get("/api/v1/invitations", headers=APPROVER).status_code == 403
    rows = {r["email"]: r for r in client.get("/api/v1/invitations", headers=ADMIN).json()}
    assert rows["a@example.com"]["status"] == "pending"

    url = "/api/v1/invitations/{}/{}"
    assert client.post(url.format(rows["a@example.com"]["id"], "resend"), headers=ADMIN).status_code == 202
    assert client.post(url.format(rows["b@example.com"]["id"], "revoke"), headers=ADMIN).status_code == 204
    after = {r["email"]: r for r in client.get("/api/v1/invitations", headers=ADMIN).json()}
    assert after["a@example.com"]["resent"] and after["b@example.com"]["status"] == "revoked"
    open_link = lambda token: client.post("/api/v1/auth/invitation", json={"token": token}).status_code
    assert [open_link(links[0]), open_link(links[1]), open_link(links[2])] == [400, 400, 200]


def test_reset_link_for_a_username(client):  # noqa: F811
    assert client.post("/api/v1/users/approver/reset-link", headers=APPROVER).status_code == 403
    r = client.post("/api/v1/users/approver/reset-link", headers=ADMIN).json()
    token = r["link"].split("#token=")[1]
    new = "a-long-new-password"
    assert client.post("/api/v1/auth/reset", json={"token": token, "password": new}).status_code == 204
    assert client.post("/api/v1/auth/login",
                       json={"username": "approver", "password": new}).status_code == 200


def test_policy_simulate_restore_and_hidden_rules(client):  # noqa: F811
    before = client.get(RULES + "/history", headers=ADMIN).json()
    requests_before = len(client.get("/api/v1/requests", headers=ADMIN).json())
    draft = [{"field": "refund_amount", "rule": "max", "value": 500},
             {"field": "refund_amount", "rule": "finance_above", "value": 300}]

    def run(value):
        return client.post(RULES + "/simulate", headers=ADMIN,
                           json={"value": value, "rules": draft}).json()

    assert (run(200)["approver"], run(300)["approver"], run(400)["approver"]) == (
        "APPROVER", "APPROVER", "FINANCE_APPROVER")
    assert run(500)["outcome"] == "ALLOWED" and run(501)["outcome"] == "BLOCKED"
    assert len(client.get("/api/v1/requests", headers=ADMIN).json()) == requests_before
    assert client.get(RULES + "/history", headers=ADMIN).json() == before  # nothing was saved

    assert client.put(RULES, headers=ADMIN, json={"rules": draft}).status_code == 200
    restored = client.post(RULES + "/restore", headers=ADMIN, json={"version": before[0]["version"]})
    assert restored.json()["rules"] == before[0]["rules"]
    events = client.get("/api/v1/audit-logs?event_type=POLICY_RESTORED", headers=ADMIN).json()
    assert len(events) == 1
    conflict = [{"field": "refund_amount", "rule": "finance_above", "value": 900},
                {"field": "refund_amount", "rule": "admin_above", "value": 500}]
    assert client.put(RULES, headers=ADMIN, json={"rules": conflict}).status_code == 422


def test_a_rule_switched_off_is_not_applied(client):  # noqa: F811
    off = [{"field": "refund_amount", "rule": "max", "value": 10, "enabled": False}]
    assert client.put(RULES, headers=ADMIN, json={"rules": off}).status_code == 200
    assert decide(client, start(client), "APPROVE").status_code == 200


def submit(client, key, number):
    return client.post("/api/v1/agent/actions", headers={"Authorization": f"Bearer {key}"},
                       json={"external_id": f"job-{number}", "tool_name": "issue_credit",
                             "summary": "Credit a customer", "args": {"amount": 5},
                             "risk_level": "LOW"})


def test_stop_one_agent_and_rotate_keeps_it_stopped(client):  # noqa: F811
    keys = {n: client.post("/api/v1/agents", headers=ADMIN, json={"name": n}).json()["key"]
            for n in ("alpha-bot", "beta-bot")}
    body = {"names": ["alpha-bot"], "stop": True, "reason": "strange behaviour"}
    assert client.post("/api/v1/agents-emergency", headers=APPROVER, json=body).status_code == 403
    assert client.post("/api/v1/agents-emergency", headers=ADMIN, json=body).status_code == 200
    assert submit(client, keys["alpha-bot"], 1).status_code == 423
    assert submit(client, keys["beta-bot"], 1).status_code == 201

    client.post("/api/v1/agents/alpha-bot/disable", headers=ADMIN)
    rotated = client.post("/api/v1/agents/alpha-bot/new-key", headers=ADMIN).json()["key"]
    assert submit(client, rotated, 2).status_code == 401  # still disabled
    assert client.post("/api/v1/agents/alpha-bot/enable", headers=ADMIN).status_code == 204
    assert submit(client, rotated, 2).status_code == 423  # still stopped
    client.post("/api/v1/agents-emergency", headers=ADMIN, json={**body, "stop": False})
    assert submit(client, rotated, 2).status_code == 201
    log = client.get("/api/v1/audit-logs?thread_id=agents", headers=ADMIN).json()
    assert {"AGENT_STOPPED", "AGENT_RESUMED"} <= {e["event_type"] for e in log}
    # An agent key is not a sign-in, so it cannot approve.
    rid = client.get("/api/v1/requests?state=open", headers=ADMIN).json()[0]["id"]
    assert decide(client, rid, "APPROVE",
                  headers={"Authorization": f"Bearer {rotated}"}).status_code == 401


def test_totals_and_audit_pages(client):  # noqa: F811
    for _ in range(3):
        start(client)
    r = client.get("/api/v1/requests?state=open&limit=2", headers=ADMIN)
    assert r.headers["X-Total-Count"] == "3" and len(r.json()) == 2
    nxt = client.get(f"/api/v1/requests?state=open&limit=2&before={r.headers['X-Next-Cursor']}",
                     headers=ADMIN)
    assert nxt.headers["X-Total-Count"] == "3" and len(nxt.json()) == 1
    page = client.get("/api/v1/audit-logs?order=desc&limit=2&offset=2&actor_id=approver", headers=ADMIN)
    everything = client.get("/api/v1/audit-logs?actor_id=approver", headers=ADMIN).json()
    assert page.headers["X-Total-Count"] == str(len(everything))
    assert [e["seq_id"] for e in page.json()] == [e["seq_id"] for e in everything][::-1][2:4]
    exported = client.get("/api/v1/audit-logs?format=csv&actor_id=approver&limit=1", headers=ADMIN)
    assert len(exported.text.strip().splitlines()) == len(everything) + 1

    renamed = client.patch("/api/v1/organization", headers=ADMIN, json={"name": "New name"})
    assert renamed.status_code == 200
    assert client.patch("/api/v1/organization", headers=APPROVER,
                        json={"name": "Nope"}).status_code == 403
