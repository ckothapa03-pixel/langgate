import asyncio

import httpx

from app import sla
from app.auth import make_token
from app.main import create_app

HEADERS = {"Authorization": f"Bearer {make_token('admin', 'access', 600)}"}


def test_overdue_request_expires_without_running_the_tool(tmp_path, monkeypatch):
    async def scenario():
        app = create_app(str(tmp_path))
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://t", headers=HEADERS) as c:
                run = (await c.post("/api/v1/workflows/warranty_refund_v1/runs",
                                    json={"order_id": "A", "proposed_amount": 400})).json()
                url = f"/api/v1/requests/{run['request_id']}"
                await sla.sweep(app.state)  # still in time
                assert (await c.get(url)).json()["status"] == "PENDING"

                monkeypatch.setenv("SLA_MEDIUM_SECONDS", "0")
                late = await c.post(f"{url}/decide", headers={"Idempotency-Key": "k"},
                                    json={"action": "APPROVE", "version": 1})
                assert late.status_code == 409
                await sla.sweep(app.state)
                assert (await c.get(url)).json()["status"] == "EXPIRED"
                snapshot = await app.state.graph.aget_state(
                    {"configurable": {"thread_id": run["thread_id"]}})
                assert snapshot.values["status"] == "REJECTED" and not snapshot.next
                assert (await c.get("/api/v1/audit-logs/verify")).json()["valid"]

    asyncio.run(scenario())
