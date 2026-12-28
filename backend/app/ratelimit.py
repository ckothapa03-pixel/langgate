"""Caps AI requests per user, so one account cannot run up the model bill."""
import logging
import os
import time

from fastapi import HTTPException

WINDOW = 10 * 60
log = logging.getLogger("langgate.ratelimit")
# In memory: per API process, and cleared on restart.
_used: dict[str, list[float]] = {}


def ai_limit() -> int:
    return int(os.getenv("AI_REQUESTS_PER_10_MINUTES") or 20)


def redis_client():
    url = os.getenv("REDIS_URL")
    if not url:
        return None
    from redis.asyncio import from_url
    return from_url(url, socket_timeout=2)


async def shared_limit(key: str, limit: int, window: int):
    """The same limit across every API copy. Without Redis, only the in-memory one applies."""
    client = redis_client()
    if client is None:
        return
    try:
        async with client:
            count = await client.incr(f"langgate:limit:{key}")
            if count == 1:
                await client.expire(f"langgate:limit:{key}", window)
    except Exception as exc:
        log.warning("Shared limit unavailable: %s", type(exc).__name__)
        # By default a Redis outage does not stop everyone signing in.
        if os.getenv("RATE_LIMIT_FAIL_CLOSED", "").strip().lower() == "true":
            raise HTTPException(503, "Sign-in limits cannot be checked. Try again shortly.")
        return
    if count > limit:
        raise HTTPException(429, "Too many requests. Try again in a few minutes.",
                            headers={"Retry-After": str(window)})


async def forget(key: str):
    client = redis_client()
    if client is None:
        return
    try:
        async with client:
            await client.delete(f"langgate:limit:{key}")
    except Exception as exc:
        log.warning("Shared limit unavailable: %s", type(exc).__name__)


def check_ai_limit(user: str):
    limit = ai_limit()
    now = time.monotonic()
    times = [t for t in _used.get(user, []) if now - t < WINDOW]
    if len(times) >= limit:
        wait = int(WINDOW - (now - times[0])) + 1
        raise HTTPException(429, "AI request limit reached. Try again in a few minutes.",
                            headers={"Retry-After": str(wait)})
    _used[user] = [*times, now]
