from test_api import ADMIN, APPROVER, client  # noqa: F401  (client is a fixture)

NEW = {"username": "meera", "password": "first-pass-1", "role": "APPROVER"}


def sign_in(client, password):  # noqa: F811
    return client.post("/api/v1/auth/login", json={"username": "meera", "password": password})


def token(client, password="first-pass-1"):  # noqa: F811
    return {"Authorization": f"Bearer {sign_in(client, password).json()['access_token']}"}


def test_admin_manages_users_and_changes_apply_at_once(client):  # noqa: F811
    assert client.post("/api/v1/users", headers=APPROVER, json=NEW).status_code == 403
    assert client.post("/api/v1/users", headers=ADMIN, json=NEW).status_code == 201
    assert client.post("/api/v1/users", headers=ADMIN, json=NEW).status_code == 409
    mine = token(client)
    assert client.get("/api/v1/requests", headers=mine).status_code == 200

    url = "/api/v1/users/meera"
    client.patch(url, headers=ADMIN, json={"role": "ADMIN"})
    assert client.get("/api/v1/users", headers=mine).status_code == 200
    client.patch(url, headers=ADMIN, json={"password": "second-pass-2"})
    assert client.get("/api/v1/requests", headers=mine).status_code == 401
    assert sign_in(client, "first-pass-1").status_code == 401
    mine = token(client, "second-pass-2")

    client.patch(url, headers=ADMIN, json={"active": False})
    assert client.get("/api/v1/requests", headers=mine).status_code == 401
    assert sign_in(client, "second-pass-2").status_code == 401

    listing = client.get("/api/v1/users", headers=ADMIN).json()
    assert all(set(u) == {"username", "full_name", "role", "active", "mfa", "sso_linked"} for u in listing)
    log = client.get("/api/v1/audit-logs", headers=ADMIN).text
    assert "USER_CREATED" in log and "second-pass-2" not in log
    assert client.get("/api/v1/audit-logs/verify", headers=ADMIN).json()["valid"]


def test_admin_cannot_lock_themselves_out(client):  # noqa: F811
    for change in ({"active": False}, {"role": "OPERATOR"}):
        assert client.patch("/api/v1/users/admin", headers=ADMIN, json=change).status_code == 409
