"""Webhook and email alerts for HIGH and CRITICAL requests.

Sent in the background: a slow or broken receiver never delays an approval.
Alerts are not stored, so one can be lost if the server stops mid-send.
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


def send_email(text: str) -> bool:
    message = EmailMessage()
    message["Subject"] = text[:150].replace("\r", " ").replace("\n", " ")
    message["From"] = os.getenv("ALERT_EMAIL_FROM") or os.getenv("SMTP_USER", "")
    message["To"] = os.getenv("ALERT_EMAIL_TO", "")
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


def alert(event: str, row):
    if row.risk_level not in ALERT_LEVELS:
        return
    text = f"LangGate {event} [{row.risk_level}]: {row.summary}"
    url = os.getenv("WEBHOOK_URL")
    if url:
        payload = {"event": event, "request_id": row.id, "risk_level": row.risk_level,
                   "text": text}  # "text" suits Slack
        _background(deliver(url, os.getenv("WEBHOOK_SECRET", ""), payload))
    teams = os.getenv("TEAMS_WEBHOOK_URL")
    if teams:
        _background(deliver(teams, "", teams_card(text)))
    if os.getenv("SMTP_HOST") and os.getenv("ALERT_EMAIL_TO"):
        _background(asyncio.to_thread(send_email, text))
