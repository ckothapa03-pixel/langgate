from datetime import date, timedelta

from app import guardrails, notify
from test_api import ADMIN, APPROVER, client, decide, start  # noqa: F401  (client is a fixture)

SOON = (date.today() + timedelta(days=3)).isoformat()


def visit(client):  # noqa: F811
    r = client.post("/api/v1/workflows/service_visit_v1/runs", headers=APPROVER, json={
        "order_id": "CSO-7", "visit_date": SOON, "contact_name": "Asha",
        "contact_email": "asha@example.com", "parts": ["battery"]})
    assert r.status_code == 201, r.text
    return r.json()["request_id"]


def edit(client, rid, **changes):  # noqa: F811
    args = client.get(f"/api/v1/requests/{rid}", headers=ADMIN).json()["proposed_args"]
    return decide(client, rid, "EDIT_AND_APPROVE", reason="change",
                  modified_args={**args, **changes})


def test_nested_list_and_date_values_are_checked(client):  # noqa: F811
    rid = visit(client)
    for changes in ({"visit_date": "2000-01-01"}, {"visit_date": "soon"},
                    {"contact": {"name": "Asha", "email": "not-an-email"}},
                    {"parts": ["a"] * 6}, {"order_id": "other"}):
        assert edit(client, rid, **changes).status_code == 400, changes
    r = edit(client, rid, parts=["charger", "screen"])
    assert r.status_code == 200 and r.json()["result_message"] == f"Visit booked for {SOON} (simulated, nothing was sent)"


def test_finance_rule_sets_who_may_approve(client):  # noqa: F811
    rules = {"rules": [{"field": "refund_amount", "rule": "finance_above", "value": 300}]}
    client.put("/api/v1/policies/issue_refund", headers=ADMIN, json=rules)
    client.post("/api/v1/users", headers=ADMIN, json={
        "username": "fin", "password": "finance-pass-1", "role": "FINANCE_APPROVER"})
    token = client.post("/api/v1/auth/login",
                        json={"username": "fin", "password": "finance-pass-1"}).json()["access_token"]
    rid = start(client)  # 400
    found = client.get("/api/v1/requests", headers=ADMIN,
                       params={"assigned_role": "FINANCE_APPROVER"}).json()
    assert [x["id"] for x in found] == [rid]
    assert decide(client, rid, "APPROVE").status_code == 403
    assert decide(client, rid, "APPROVE",
                  headers={"Authorization": f"Bearer {token}"}).status_code == 200


def test_read_only_sql():
    assert guardrails.read_only_sql("SELECT * FROM orders WHERE id = 1")
    assert guardrails.read_only_sql("WITH a AS (SELECT 1) SELECT * FROM a")
    for text in ("DELETE FROM orders", "SELECT 1; DROP TABLE orders", "not sql at all (",
                 "WITH a AS (DELETE FROM orders RETURNING *) SELECT * FROM a",
                 "SELECT * INTO copy FROM orders", "SELECT * FROM orders FOR UPDATE"):
        assert not guardrails.read_only_sql(text), text


def test_teams_card_carries_the_text():
    card = notify.teams_card("hello")
    assert card["attachments"][0]["content"]["body"][0]["text"] == "hello"


def test_allowed_domain_matching():
    assert guardrails.allowed_domain("asha@example.com", ["example.com"])
    assert not guardrails.allowed_domain("asha@evil.test", ["example.com"])
    assert not guardrails.allowed_domain("a@b@example.com", ["example.com"])
