from test_api import ADMIN, APPROVER, client, decide, start  # noqa: F401  (client is a fixture)


def test_the_creator_cannot_approve_their_own_request(client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("REQUIRE_SECOND_PERSON", "true")
    rid = start(client)
    creator = client.get(f"/api/v1/requests/{rid}", headers=ADMIN).json()["created_by"]
    same, other = (APPROVER, ADMIN) if creator == "approver" else (ADMIN, APPROVER)
    if creator not in ("approver", "admin"):
        raise AssertionError(f"test expects an approver or admin to start runs, got {creator}")
    r = decide(client, rid, "APPROVE", headers=same)
    assert r.status_code == 403 and "someone else" in r.text
    assert decide(client, rid, "APPROVE", headers=other).status_code == 200
    # Turning a request down is always allowed.
    assert decide(client, start(client), "REJECT", reason="mistake", headers=same).status_code == 200
