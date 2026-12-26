import asyncio

import httpx
import pytest
from sqlalchemy import update

from app import audit, recovery
from app.auth import make_token
from app.db import HITLRequest
from app.main import create_app

HEADERS = {"Authorization": f"Bearer {make_token('admin', 'access', 600)}"}


@pytest.mark.parametrize("crash,expected", [
    ("before_decision_logged", "PENDING"),
    ("after_decision_logged", "UNKNOWN"),
    ("after_workflow_finished", "APPROVED"),
])
def test_stuck_request_is_repaired(tmp_path, crash, expected):
    async def scenario():
        app = create_app(str(tmp_path))
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://t", headers=HEADERS) as c:
                run = (await c.post("/api/v1/workflows/warranty_refund_v1/runs",
                                    json={"order_id": "A", "proposed_amount": 400})).json()
                rid = run["request_id"]
                if crash == "after_workflow_finished":
                    await c.post(f"/api/v1/requests/{rid}/decide", headers={"Idempotency-Key": "k"},
                                 json={"action": "APPROVE", "version": 1})
                async with app.state.sessions() as db:
                    await db.execute(update(HITLRequest).values(status="RESUMING"))
                    await db.commit()
                if crash == "after_decision_logged":
                    await audit.append(app.state.sessions, request_id=rid, thread_id=run["thread_id"],
                                       event_type="APPROVED", actor_id="admin")

                seen = {}
                await recovery.sweep(app.state, seen, stuck_after=60)  # too recent to touch
                assert (await c.get(f"/api/v1/requests/{rid}")).json()["status"] == "RESUMING"
                await recovery.sweep(app.state, seen, stuck_after=0)
                assert (await c.get(f"/api/v1/requests/{rid}")).json()["status"] == expected
                assert (await c.get("/api/v1/audit-logs/verify")).json()["valid"]

    asyncio.run(scenario())
