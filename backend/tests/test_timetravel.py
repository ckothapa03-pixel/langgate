import asyncio

import httpx

from app.auth import make_token
from app.main import create_app


def bearer(user):
    return {"Authorization": f"Bearer {make_token(user, 'access', 600)}"}


def test_reopen_rejected_request_but_never_a_paid_one(tmp_path):
    async def scenario():
        app = create_app(str(tmp_path))
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://t",
                                         headers=bearer("admin")) as c:
                async def decide(rid, action, key):
                    return await c.post(f"/api/v1/requests/{rid}/decide",
                                        headers={"Idempotency-Key": key},
                                        json={"action": action, "version": 1, "reason": "r"})

                run = (await c.post("/api/v1/workflows/warranty_refund_v1/runs",
                                    json={"order_id": "A", "proposed_amount": 400})).json()
                thread = f"/api/v1/threads/{run['thread_id']}"
                await decide(run["request_id"], "REJECT", "k1")

                history = (await c.get(f"{thread}/history")).json()
                point = next(s for s in history if s["rewindable"])
                body = {"checkpoint_id": point["checkpoint_id"], "reason": "new evidence",
                        "proposed_amount": 300}
                assert (await c.post(f"{thread}/rewind", json=body,
                                     headers=bearer("approver"))).status_code == 403

                first, second = await asyncio.gather(c.post(f"{thread}/rewind", json=body),
                                                     c.post(f"{thread}/rewind", json=body))
                assert sorted([first.status_code, second.status_code]) == [201, 409]
                new = first if first.status_code == 201 else second
                rid = new.json()["request_id"]
                row = (await c.get(f"/api/v1/requests/{rid}")).json()
                assert row["status"] == "PENDING" and row["proposed_args"]["refund_amount"] == 300
                assert (await c.get(f"/api/v1/requests/{run['request_id']}")).json()["status"] == "REJECTED"

                result = await decide(rid, "APPROVE", "k2")
                assert result.json()["result_message"] == "Refunded INR 300.00 (simulated, nothing was sent)"
                assert (await c.post(f"{thread}/rewind", json=body)).status_code == 409
                assert not any(s["rewindable"] for s in (await c.get(f"{thread}/history")).json())
                assert (await c.get("/api/v1/audit-logs/verify")).json()["valid"]

    asyncio.run(scenario())
