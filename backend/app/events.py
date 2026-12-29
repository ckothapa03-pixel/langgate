"""Live updates: publish an event, and every connected browser receives it.

Uses Redis when REDIS_URL is set, so it works across several API replicas.
Without it, events stay inside this one process (fine for local development).
"""
import asyncio
import json
import logging
import os
from contextlib import asynccontextmanager

from . import tenant

CHANNEL = "langgate:events"
log = logging.getLogger("langgate.events")


class MemoryBroker:
    def __init__(self):
        self.queues: set[asyncio.Queue] = set()

    async def publish(self, event: dict):
        for queue in self.queues:
            queue.put_nowait(event)

    @asynccontextmanager
    async def subscribe(self):
        queue: asyncio.Queue = asyncio.Queue()
        self.queues.add(queue)

        async def receive(timeout: float):
            try:
                return await asyncio.wait_for(queue.get(), timeout)
            except TimeoutError:
                return None

        try:
            yield receive
        finally:
            self.queues.discard(queue)

    async def close(self):
        pass


class RedisBroker:
    def __init__(self, url: str):
        from redis.asyncio import Redis

        self.redis = Redis.from_url(url)

    async def publish(self, event: dict):
        await self.redis.publish(CHANNEL, json.dumps(event))

    @asynccontextmanager
    async def subscribe(self):
        async with self.redis.pubsub() as pubsub:
            await pubsub.subscribe(CHANNEL)

            async def receive(timeout: float):
                message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=timeout)
                return json.loads(message["data"]) if message else None

            yield receive

    async def close(self):
        await self.redis.aclose()


def create_broker():
    url = os.getenv("REDIS_URL")
    return RedisBroker(url) if url else MemoryBroker()


def for_organization(event: dict | None, org: str) -> dict | None:
    """The event without its owner, or nothing if it belongs to someone else. Every listener
    shares the same object, so it is never changed here."""
    if not event or event.get("org") != org:
        return None
    return {key: value for key, value in event.items() if key != "org"}


async def publish(broker, event_type: str, request_id: str):
    # A lost notification must never fail an approval that already happened.
    try:
        owner = tenant.current.get()
        await broker.publish({"type": event_type, "request_id": request_id,
                              **({"org": owner} if owner else {})})
    except Exception:
        log.exception("Could not publish %s for %s", event_type, request_id)
