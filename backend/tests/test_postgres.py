"""Races that only a real database can show. Runs when TEST_DATABASE_URL is set."""
import asyncio
import os
import uuid
from contextlib import nullcontext

import httpx
import pytest

from app import audit
from app.main import create_app
from test_api import ADMIN, APPROVER

URL = os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL is not set")


def test_two_api_copies_cannot_refund_one_order_twice(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setenv("ALLOW_REPEAT_ACTIONS", "false")
    order = f"PG-{uuid.uuid4().hex[:10]}"
    # Separate servers do not share a Python lock, so only the database may protect us here.
    monkeypatch.setattr(audit, "_lock", nullcontext())

    async def scenario():
        apps = [create_app(str(tmp_path)), create_app(str(tmp_path))]
        async with apps[0].router.lifespan_context(apps[0]):
            async with apps[1].router.lifespan_context(apps[1]):
                one, two = [httpx.AsyncClient(transport=httpx.ASGITransport(app=a),
                                              base_url="http://t") for a in apps]
                ids = []
                for _ in range(6):
                    r = await one.post("/api/v1/workflows/warranty_refund_v1/runs", headers=APPROVER,
                                       json={"order_id": order, "proposed_amount": 400})
                    ids.append(r.json()["request_id"])
                replies = await asyncio.gather(*(
                    (one if n % 2 else two).post(
                        f"/api/v1/requests/{rid}/decide",
                        headers={**APPROVER, "Idempotency-Key": str(uuid.uuid4())},
                        json={"action": "APPROVE", "version": 1})
                    for n, rid in enumerate(ids)))
                assert sorted(r.status_code for r in replies) == [200, 409, 409, 409, 409, 409]
                check = await two.get("/api/v1/audit-logs/verify", headers=ADMIN)
                assert check.json()["valid"]

    asyncio.run(scenario())
