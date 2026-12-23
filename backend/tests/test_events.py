import asyncio
import os

import pytest

from app.events import MemoryBroker, RedisBroker, publish


async def round_trip(broker):
    async with broker.subscribe() as receive:
        await publish(broker, "REQUEST_CREATED", "r1")
        event = None
        for _ in range(20):
            event = event or await receive(0.1)
        assert event == {"type": "REQUEST_CREATED", "request_id": "r1"}
    await broker.close()


def test_memory_broker():
    asyncio.run(round_trip(MemoryBroker()))


@pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="no Redis available")
def test_redis_broker():
    asyncio.run(round_trip(RedisBroker(os.environ["TEST_REDIS_URL"])))


def test_publish_failure_does_not_raise():
    class Broken:
        async def publish(self, event):
            raise ConnectionError

    asyncio.run(publish(Broken(), "REQUEST_UPDATED", "r1"))
