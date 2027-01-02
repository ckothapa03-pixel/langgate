"""M0.5: server totals, one set of filters and a cursor for every queue."""
import time
from datetime import datetime, timezone

from sqlalchemy import select

from app.db import AgentKey, HITLRequest
from test_api import ADMIN, client, decide, start  # noqa: F401  (client is a fixture)
from test_intake_recovery import database
from test_orders_agents import agent


def listed(client, **params):  # noqa: F811
    r = client.get("/api/v1/requests", headers=ADMIN, params=params)
    assert r.status_code == 200, r.text
    return r


def add(client, count, status, **values):  # noqa: F811
    """Rows written straight to the table, to have hundreds of them."""
    async def insert(db):
        model = await db.scalar(select(HITLRequest).limit(1))
        columns = {c.name: getattr(model, c.name) for c in HITLRequest.__table__.columns}
        for number in range(count):
            db.add(HITLRequest(**{**columns, "id": f"{status.lower()}-{number:04}",
                                  "thread_id": f"thr-{status}-{number}", "idempotency_key": None,
                                  "summary": f"{status} number {number:04}", "status": status,
                                  "created_at": f"2020-01-01T00:{number // 60:02}:{number % 60:02}+00:00",
                                  **values}))

    database(client, insert)


def test_needs_checking_is_its_own_queue_with_the_same_filters_and_total(client):  # noqa: F811
    start(client)
    add(client, 3, "UNKNOWN", execution_status="UNKNOWN", risk_level="LOW")
    add(client, 2, "APPROVED", execution_status="DONE", risk_level="LOW")
    assert listed(client, state="investigate").headers["X-Total-Count"] == "3"
    assert listed(client, state="closed").headers["X-Total-Count"] == "2"
    assert listed(client, state="decided").headers["X-Total-Count"] == "5"  # unchanged for clients
    page = listed(client, state="investigate", limit=2, risk_level="LOW")
    assert (len(page.json()), page.headers["X-Total-Count"]) == (2, "3")
    rest = listed(client, state="investigate", limit=2, risk_level="LOW",
                  before=page.headers["X-Next-Cursor"])
    assert len(rest.json()) == 1 and {r["status"] for r in page.json() + rest.json()} == {"UNKNOWN"}


def test_record_251_is_reachable_by_cursor_and_by_search(client):  # noqa: F811
    start(client)
    add(client, 251, "REJECTED")
    seen, before = [], None
    while True:
        page = listed(client, state="closed", limit=50, **({"before": before} if before else {}))
        assert page.headers["X-Total-Count"] == "251"
        seen += [r["id"] for r in page.json()]
        before = page.headers.get("X-Next-Cursor")
        if not before:
            break
    assert len(seen) == len(set(seen)) == 251 and seen[-1] == "rejected-0000"
    found = listed(client, state="closed", q="number 0000").json()
    assert [r["id"] for r in found] == ["rejected-0000"]


def test_the_summary_counts_the_whole_queue(client):  # noqa: F811
    start(client)
    add(client, 205, "PENDING", risk_level="HIGH",
        created_at=datetime.now(timezone.utc).isoformat())
    add(client, 2, "UNKNOWN")
    summary = client.get("/api/v1/queue-summary", headers=ADMIN).json()
    assert (summary["pending"], summary["high_risk_pending"], summary["needs_checking"]) == (206, 205, 2)
    assert listed(client, state="open", risk_level="HIGH,CRITICAL").headers["X-Total-Count"] == "205"


def test_an_expired_key_is_not_an_active_agent(client):  # noqa: F811
    agent(client, "billing")
    agent(client, "old")

    async def expire(db):
        row = await db.scalar(select(AgentKey).where(AgentKey.name == "old"))
        row.expires_at = time.time() - 1

    database(client, expire)
    states = {a["name"]: a["state"] for a in client.get("/api/v1/agents", headers=ADMIN).json()}
    assert states == {"billing": "active", "old": "expired"}


def test_password_rules_match_what_the_server_accepts(client, monkeypatch):  # noqa: F811
    rules = client.get("/api/v1/users/password-rules", headers=ADMIN).json()
    assert rules == {"min_length": 8, "email_required": False}
    monkeypatch.setenv("APP_ENV", "production")
    assert client.get("/api/v1/users/password-rules", headers=ADMIN).json()["min_length"] == 12


def test_proposed_count_and_its_drill_down_are_the_same_three(client):  # noqa: F811
    first, _, _ = start(client), start(client), start(client)
    decide(client, first, "APPROVE")
    report = client.get("/api/v1/reports?days=1", headers=ADMIN).json()
    page = listed(client, created_from=report["since"])
    assert report["created"] == int(page.headers["X-Total-Count"]) == len(page.json()) == 3
    assert sorted(r["status"] for r in page.json()) == ["APPROVED", "PENDING", "PENDING"]
