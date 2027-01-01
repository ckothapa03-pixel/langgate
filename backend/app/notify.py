"""Webhook and email alerts for HIGH and CRITICAL requests.

Stored first, then sent in the background with retries, so a slow or broken receiver
never delays an approval and a restart loses nothing.
"""
import asyncio
import hashlib
import hmac
import json
import logging
import os
import smtplib
import ssl
import time
from email.message import EmailMessage

import httpx
from sqlalchemy import delete, select, update

from . import tenant
from .db import Notification

ALERT_LEVELS = {"HIGH", "CRITICAL"}
MAX_TRIES = 8  # spread over about 20 minutes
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


def send_email(text: str, to: str = "", subject: str = "") -> bool:
    message = EmailMessage()
    message["Subject"] = (subject or text)[:150].replace("\r", " ").replace("\n", " ")
    message["From"] = os.getenv("ALERT_EMAIL_FROM") or os.getenv("SMTP_USER", "")
    message["To"] = to or os.getenv("ALERT_EMAIL_TO", "")
    message.set_content(text)
    try:
        with smtplib.SMTP(os.getenv("SMTP_HOST", ""), int(os.getenv("SMTP_PORT") or 587),
                          timeout=10) as smtp:
            smtp.starttls(context=ssl.create_default_context())  # never send the password in clear
            if os.getenv("SMTP_USER"):
                smtp.login(os.getenv("SMTP_USER"), os.getenv("SMTP_PASSWORD", ""))
            smtp.send_message(message)
        return True
    except (OSError, smtplib.SMTPException) as exc:
        log.warning("Alert email failed: %s", type(exc).__name__)
        return False


def teams_card(text: str) -> dict:
    card = {"type": "AdaptiveCard", "version": "1.4",
            "body": [{"type": "TextBlock", "text": text, "wrap": True}]}
    return {"type": "message", "attachments": [
        {"contentType": "application/vnd.microsoft.card.adaptive", "content": card}]}


def _background(coroutine):
    task = asyncio.create_task(coroutine)
    _tasks.add(task)  # keep a reference until it finishes
    task.add_done_callback(_tasks.discard)


def configured() -> list[str]:
    channels = []
    if os.getenv("WEBHOOK_URL"):
        channels.append("webhook")
    if os.getenv("TEAMS_WEBHOOK_URL"):
        channels.append("teams")
    if os.getenv("SMTP_HOST") and os.getenv("ALERT_EMAIL_TO"):
        channels.append("email")
    return channels


def stage(db, event: str, row, every_level: bool = False) -> list[str]:
    """Add the alert to the caller's transaction. Returns the channels it is for."""
    # The channels configured for the installation belong to the first organization.
    if row.org_id != tenant.DEFAULT:
        return []
    channels = configured()
    if not channels or (row.risk_level not in ALERT_LEVELS and not every_level):
        return []
    payload = {"event": event, "request_id": row.id, "risk_level": row.risk_level,
               "text": f"LangGate {event} [{row.risk_level}]: {row.summary}"}  # "text" suits Slack
    if event == "REQUEST_CREATED":  # happens once per request, so receivers can ignore repeats
        payload["event_id"] = f"{row.id}:{event}"
    db.add_all(Notification(channel=c, payload=payload) for c in channels)
    return channels


def send_soon(sessions):
    _background(send_due(sessions))


async def alert(sessions, event: str, row, every_level: bool = False):
    """Store the alert, then send it in the background. It survives a restart."""
    if row.org_id != tenant.DEFAULT or not configured():
        return
    try:
        async with sessions() as db:
            if not stage(db, event, row, every_level):
                return
            await db.commit()
    except Exception:  # an alert must never break an approval
        log.exception("Could not store an alert")
        return
    send_soon(sessions)


async def send_one(channel: str, payload: dict) -> bool:
    if channel == "webhook":
        url = os.getenv("WEBHOOK_URL")
        return bool(url) and await deliver(url, os.getenv("WEBHOOK_SECRET", ""), payload, attempts=1)
    if channel == "teams":
        url = os.getenv("TEAMS_WEBHOOK_URL")
        return bool(url) and await deliver(url, "", teams_card(payload["text"]), attempts=1)
    return await asyncio.to_thread(send_email, payload["text"])


async def send_due(sessions):
    with tenant.system():  # the outbox is shared by the whole installation
        await _send_due(sessions)


async def _send_due(sessions):
    """Send what is waiting. A receiver may see an alert twice, never zero times by crash."""
    async with sessions() as db:
        rows = (await db.scalars(select(Notification).where(
            Notification.next_try <= time.time(), Notification.attempts < MAX_TRIES)
            .order_by(Notification.id).limit(50))).all()
    for row in rows:
        async with sessions() as db:
            # Claim it, so several API copies do not all send it.
            claimed = await db.execute(
                update(Notification)
                .where(Notification.id == row.id, Notification.attempts == row.attempts)
                .values(attempts=row.attempts + 1,
                        next_try=time.time() + min(3600, 10 * 2 ** row.attempts)))
            await db.commit()
        if claimed.rowcount != 1:
            continue
        if await send_one(row.channel, row.payload):
            async with sessions() as db:
                await db.execute(delete(Notification).where(Notification.id == row.id))
                await db.commit()
        elif row.attempts + 1 >= MAX_TRIES:
            log.error("Gave up on a %s alert for request %s", row.channel, row.payload["request_id"])
