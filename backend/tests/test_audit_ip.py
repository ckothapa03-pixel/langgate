from test_api import ADMIN, client, decide, start  # noqa: F401  (client is a fixture)


def test_audit_records_carry_the_callers_address(client):  # noqa: F811
    decide(client, start(client), "APPROVE")
    rows = client.get("/api/v1/audit-logs", headers=ADMIN).json()
    assert rows and all(r["ip_address"] == "testclient" for r in rows)
    assert client.get("/api/v1/audit-logs/verify", headers=ADMIN).json()["valid"]
    assert "ip_address" in client.get("/api/v1/audit-logs?format=csv", headers=ADMIN).text
