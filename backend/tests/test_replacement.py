from test_api import ADMIN, APPROVER, client, decide  # noqa: F401  (client is a fixture)

URL = "/api/v1/workflows/warranty_replacement_v1/runs"


def start(client):  # noqa: F811
    r = client.post(URL, headers=APPROVER, json={"order_id": "CSO-9", "part_name": "battery"})
    assert r.status_code == 201, r.text
    return r.json()["request_id"]


def get(client, path):  # noqa: F811
    return client.get(f"/api/v1/requests/{path}", headers=APPROVER).json()


def test_replacement_uses_the_same_gate_with_its_own_limits(client):  # noqa: F811
    rid = start(client)
    row = get(client, rid)
    assert row["tool_name"] == "send_replacement" and row["status"] == "PENDING"
    nodes = [n["id"] for n in get(client, f"{rid}/graph")["nodes"]]
    assert "replacement_gate_node" in nodes and "approval_gate_node" not in nodes

    too_many = {**row["proposed_args"], "quantity": 3}
    r = decide(client, rid, "EDIT_AND_APPROVE", reason="x", modified_args=too_many)
    assert r.status_code == 400

    r = decide(client, rid, "EDIT_AND_APPROVE", reason="needs two",
               modified_args={**row["proposed_args"], "quantity": 2, "part_name": "charger"})
    assert r.json()["result_message"] == "Replacement sent: 2 x charger (simulated, nothing was sent)", r.text


def test_rejected_replacement_reopens_as_a_replacement(client):  # noqa: F811
    rid = start(client)
    decide(client, rid, "REJECT", reason="check stock")
    thread = get(client, rid)["thread_id"]
    points = client.get(f"/api/v1/threads/{thread}/history", headers=ADMIN).json()
    body = {"checkpoint_id": next(p["checkpoint_id"] for p in points if p["rewindable"]),
            "reason": "in stock now"}
    url = f"/api/v1/threads/{thread}/rewind"
    assert client.post(url, headers=ADMIN, json={**body, "proposed_amount": 5}).status_code == 422
    r = client.post(url, headers=ADMIN, json=body)
    assert r.status_code == 201, r.text
    assert get(client, r.json()["request_id"])["tool_name"] == "send_replacement"
