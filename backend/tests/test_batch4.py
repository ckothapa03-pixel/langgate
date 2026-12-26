import asyncio
from types import SimpleNamespace

import fakeredis
import pytest

from app import events, ratelimit, sla
from app.db import now_iso


def test_the_limit_is_shared_through_redis(monkeypatch):
    server = fakeredis.FakeServer()
    monkeypatch.setattr(ratelimit, "redis_client", lambda: fakeredis.FakeAsyncRedis(server=server))

    async def run():
        for _ in range(3):
            await ratelimit.shared_limit("k", 3, 60)
        with pytest.raises(Exception, match="429"):
            await ratelimit.shared_limit("k", 3, 60)
        await ratelimit.forget("k")
        await ratelimit.shared_limit("k", 3, 60)

    asyncio.run(run())


def test_each_nearly_overdue_request_is_announced_once(monkeypatch):
    monkeypatch.setenv("SLA_HIGH_SECONDS", "100")
    sent = []

    async def publish(broker, kind, request_id):
        sent.append((kind, request_id))

    monkeypatch.setattr(events, "publish", publish)
    rows = [SimpleNamespace(id="a", risk_level="HIGH", created_at=now_iso())]
    state = SimpleNamespace(broker=None)
    asyncio.run(sla.warn(state, rows))
    assert sent == []
    monkeypatch.setenv("SLA_HIGH_SECONDS", "1")
    monkeypatch.setattr(sla, "due_soon", lambda row: True)
    asyncio.run(sla.warn(state, rows))
    asyncio.run(sla.warn(state, rows))
    assert sent == [("SLA_WARNING", "a")]
