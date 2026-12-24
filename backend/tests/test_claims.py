import asyncio

import httpx

from app.auth import make_token
from app.main import create_app


def bearer(user):
    return {"Authorization": f"Bearer {make_token(user, 'access', 600)}"}


def test_claim_blocks_others_until_released_or_expired(tmp_path, monkeypatch):
    async def scenario():
        app = create_app(str(tmp_path))
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
                run = (await c.post("/api/v1/workflows/warranty_refund_v1/runs", headers=bearer("admin"),
                                    json={"order_id": "A", "proposed_amount": 400})).json()
                url = f"/api/v1/requests/{run['request_id']}"
                a, b = bearer("approver"), bearer("admin")

                first, second = await asyncio.gather(c.post(f"{url}/claim", headers=a),
                                                     c.post(f"{url}/claim", headers=b))
                assert sorted([first.status_code, second.status_code]) == [200, 409]
                owner, other = (a, b) if first.status_code == 200 else (b, a)
                body = {"action": "APPROVE", "version": 1}
                blocked = await c.post(f"{url}/decide", json=body,
                                       headers={**other, "Idempotency-Key": "k1"})
                assert blocked.status_code == 409
                listed = (await c.get("/api/v1/requests", headers=a)).json()[0]
                assert listed["claimed_by"]

                await c.post(f"{url}/release", headers=owner)
                monkeypatch.setenv("CLAIM_SECONDS", "0")  # expires at once
                await c.post(f"{url}/claim", headers=a)
                monkeypatch.delenv("CLAIM_SECONDS")
                assert (await c.post(f"{url}/claim", headers=b)).status_code == 200
                assert (await c.post(f"{url}/release", headers=a)).status_code == 403
                done = await c.post(f"{url}/decide", json=body, headers={**b, "Idempotency-Key": "k2"})
                assert done.status_code == 200

    asyncio.run(scenario())
