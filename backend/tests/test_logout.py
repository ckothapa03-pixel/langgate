from test_api import client  # noqa: F401  (fixture)


def sign_in(client):  # noqa: F811
    r = client.post("/api/v1/auth/login",
                    json={"username": "approver", "password": "langgate-dev"})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}, client.cookies["langgate_refresh"]


def test_sign_out_ends_copied_tokens_but_not_other_sessions(client):  # noqa: F811
    other, _ = sign_in(client)
    mine, cookie = sign_in(client)
    assert client.get("/api/v1/requests", headers=mine).status_code == 200

    assert client.post("/api/v1/auth/logout").status_code == 204

    assert client.get("/api/v1/requests", headers=mine).status_code == 401
    client.cookies.set("langgate_refresh", cookie, path="/api/v1/auth")  # a stolen copy
    assert client.post("/api/v1/auth/refresh").status_code == 401
    assert client.get("/api/v1/requests", headers=other).status_code == 200
