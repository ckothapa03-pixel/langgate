"""Signed webhook alerts for HIGH and CRITICAL requests.

Sent in the background: a slow or broken receiver never delays an approval.
Alerts are not stored, so one can be lost if the server stops mid-send.
"""
import asyncio
import hashlib
import hmac
import json
import logging
import os
import time

import httpx

ALERT_LEVELS = {"HIGH", "CRITICAL"}
log = logging.getLogger("langgate.notify")
_tasks: set[asyncio.Task] = set()


def sign(secret: str, timestamp: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), timestamp.encode() + b"." + body,
                                hashlib.sha256).hexdigest()


async def deliver(url: str, secret: str, payload: dict, attempts: int = 3,
                  transport: httpx.AsyncBaseTransport | None = None) -> bool:
    body = json.dumps(payload).encode()
    async with httpx.AsyncClient(timeout=5, transport=transport) as client:
        for attempt in range(1, attempts + 1):
            timestamp = str(int(time.time()))
            headers = {"Content-Type": "application/json", "X-LangGate-Timestamp": timestamp}
            if secret:
                headers["X-LangGate-Signature"] = sign(secret, timestamp, body)
            try:
                (await client.post(url, content=body, headers=headers)).raise_for_status()
                return True
            except httpx.HTTPError as exc:
                # Do not log the URL: Slack webhook URLs are secrets.
                log.warning("Alert attempt %s failed: %s", attempt, type(exc).__name__)
                if attempt < attempts:
                    await asyncio.sleep(2 ** attempt)
    return False


def alert(event: str, row):
    url = os.getenv("WEBHOOK_URL")
    if not url or row.risk_level not in ALERT_LEVELS:
        return
    payload = {"event": event, "request_id": row.id, "risk_level": row.risk_level,
               "text": f"LangGate {event} [{row.risk_level}]: {row.summary}"}  # "text" suits Slack
    task = asyncio.create_task(deliver(url, os.getenv("WEBHOOK_SECRET", ""), payload))
    _tasks.add(task)  # keep a reference until it finishes
    task.add_done_callback(_tasks.discard)
