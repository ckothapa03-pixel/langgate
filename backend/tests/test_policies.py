from test_api import ADMIN, APPROVER, client, decide, start  # noqa: F401  (client is a fixture)

URL = "/api/v1/policies/issue_refund"


def rules(*pairs):
    return {"rules": [{"field": "refund_amount", "rule": r, "value": v} for r, v in pairs]}


def test_only_admins_can_change_policies(client):  # noqa: F811
    assert client.get("/api/v1/policies", headers=APPROVER).status_code == 403
    assert client.put(URL, headers=APPROVER, json=rules()).status_code == 403
    bad = {"rules": [{"field": "order_id", "rule": "max", "value": 1}]}
    assert client.put(URL, headers=ADMIN, json=bad).status_code == 422


def test_changes_apply_at_once_and_route_large_amounts_to_an_admin(client):  # noqa: F811
    rid = start(client)  # proposes 400
    assert client.put(URL, headers=ADMIN, json=rules(("admin_above", 300))).status_code == 200
    r = decide(client, rid, "APPROVE")
    assert r.status_code == 403 and "Only an admin" in r.text
    assert client.get(f"/api/v1/requests/{rid}", headers=ADMIN).json()["status"] == "PENDING"
    assert decide(client, rid, "APPROVE", headers=ADMIN).status_code == 200

    client.put(URL, headers=ADMIN, json=rules(("max", 100)))
    assert decide(client, start(client), "APPROVE").status_code == 400
    assert decide(client, start(client), "REJECT", reason="no").status_code == 200

    log = client.get("/api/v1/audit-logs", headers=ADMIN).text
    assert "POLICY_UPDATED" in log
    assert client.get("/api/v1/audit-logs/verify", headers=ADMIN).json()["valid"]
