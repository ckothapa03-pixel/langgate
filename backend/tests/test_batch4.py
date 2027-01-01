import asyncio

import fakeredis
import pytest

from app import ratelimit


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
