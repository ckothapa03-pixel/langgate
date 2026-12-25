"""Caps AI requests per user, so one account cannot run up the model bill."""
import os
import time

from fastapi import HTTPException

WINDOW = 10 * 60
# In memory: per API process, and cleared on restart.
_used: dict[str, list[float]] = {}


def check_ai_limit(user: str):
    limit = int(os.getenv("AI_REQUESTS_PER_10_MINUTES") or 20)
    now = time.monotonic()
    times = [t for t in _used.get(user, []) if now - t < WINDOW]
    if len(times) >= limit:
        wait = int(WINDOW - (now - times[0])) + 1
        raise HTTPException(429, "AI request limit reached. Try again in a few minutes.",
                            headers={"Retry-After": str(wait)})
    _used[user] = [*times, now]
