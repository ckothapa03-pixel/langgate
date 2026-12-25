from test_api import APPROVER, client, decide, start  # noqa: F401  (client is a fixture)


def fetch(client, **params):  # noqa: F811
    return client.get("/api/v1/requests", headers=APPROVER, params=params)


def test_pages_cover_every_request_once(client):  # noqa: F811
    made = [start(client) for _ in range(5)]
    seen, cursor = [], None
    while True:
        r = fetch(client, limit=2, **({"before": cursor} if cursor else {}))
        seen += [row["id"] for row in r.json()]
        cursor = r.headers.get("X-Next-Cursor")
        if not cursor:
            break
    assert seen == made[::-1]
    assert fetch(client, before="rubbish").status_code == 422


def test_an_old_pending_request_stays_in_the_open_list(client):  # noqa: F811
    oldest = start(client)
    for _ in range(3):
        decide(client, start(client), "APPROVE")
    assert [r["id"] for r in fetch(client, state="open", limit=1).json()] == [oldest]
    assert len(fetch(client, state="decided").json()) == 3
