from test_escalation_mfa import age
from test_api import ADMIN, client, decide, start  # noqa: F401  (client is a fixture)


def ids(client, **params):  # noqa: F811
    r = client.get("/api/v1/requests", headers=ADMIN, params=params)
    assert r.status_code == 200, r.text
    return [row["id"] for row in r.json()]


def test_queue_filters(client, monkeypatch):  # noqa: F811
    rid = start(client)
    assert ids(client, tool_name="issue_refund") == [rid]
    assert ids(client, workflow_name="warranty_refund_v1") == [rid]
    assert ids(client, tool_name="send_replacement") == []
    assert ids(client, created_from="2000-01-01", created_to="2999-01-01") == [rid]
    assert ids(client, created_to="2000-01-01") == []
    assert ids(client, sla_status="breached") == [] == ids(client, sla_status="due_soon")
    # Due soon is the last quarter of the limit, so a new request is not due soon yet.
    monkeypatch.setenv("SLA_MEDIUM_SECONDS", "60")
    assert ids(client, sla_status="due_soon") == []
    age(client, rid, 50)
    assert ids(client, sla_status="due_soon") == [rid]
    monkeypatch.setenv("SLA_MEDIUM_SECONDS", "-1")
    assert ids(client, sla_status="breached") == [rid]


def test_audit_log_has_role_browser_and_filters(client):  # noqa: F811
    r = client.post("/api/v1/workflows/warranty_refund_v1/runs",
                    headers={**ADMIN, "User-Agent": "TestBrowser", "X-Request-ID": "abc-12345678"},
                    json={"order_id": "CSO-1", "proposed_amount": 100})
    assert r.headers["X-Request-ID"] == "abc-12345678"
    decide(client, r.json()["request_id"], "APPROVE")

    def log(**params):
        return client.get("/api/v1/audit-logs", headers=ADMIN, params=params).json()

    created = log(event_type="CREATED")[0]
    assert created["actor_role"] == "ADMIN" and created["user_agent"] == "TestBrowser"
    assert {row["event_type"] for row in log(actor_id="approver")} == {"APPROVED", "RESUMED"}
    assert log(to="2000-01-01") == [] and len(log(**{"from": "2000-01-01"})) == 3
    assert client.get("/api/v1/audit-logs/verify", headers=ADMIN).json()["valid"]


def test_metrics_names(client):  # noqa: F811
    start(client)
    text = client.get("/metrics").text
    assert 'langgate_queue_depth{risk_level="MEDIUM"} 1' in text
    assert "langgate_sla_breaches_total 0" in text

