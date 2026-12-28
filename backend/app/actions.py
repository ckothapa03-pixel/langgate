"""Carries out an approved action by calling your payment or shipping service.

It tries again by itself only when no connection could be made, so nothing was sent.
Any other doubt goes to a person. Every call carries the same Idempotency-Key for the
same case, including an admin's retry. Your service must ignore a key it has already handled: that is what stops a
second refund after a timeout or a crash.
"""
import json
import logging
import os
import time

from urllib.parse import quote

import httpx

from .notify import sign

ATTEMPTS = 3
log = logging.getLogger("langgate.actions")


class ActionError(RuntimeError):
    """The outcome is unknown: the action may or may not have happened."""


class ActionRefused(ActionError):
    """The service said no, so nothing happened."""


class ActionUnreachable(ActionError):
    """No connection could be made, so nothing was sent. Safe to try again later."""


def status_check_enabled() -> bool:
    return bool(os.getenv("ACTION_URL")) and os.getenv("ACTION_STATUS_CHECK", "").lower() == "true"


def lookup(key: str, transport: httpx.BaseTransport | None = None) -> str | None:
    """Ask the service whether it carried out this key. Returns its reference only if it says so.

    Anything else, including "I do not know it", returns None and a person decides: a call
    that is still on its way could yet arrive.
    """
    path = f"/status/{quote(key, safe='')}"
    timestamp = str(int(time.time()))
    headers = {"X-LangGate-Timestamp": timestamp,
               "X-LangGate-Signature": sign(os.getenv("ACTION_SECRET", ""), timestamp, path.encode())}
    try:
        with httpx.Client(timeout=5, transport=transport) as client:
            response = client.get(os.environ["ACTION_URL"].rstrip("/") + path, headers=headers)
        body = response.json() if response.status_code == 200 else {}
        if body.get("state") == "DONE":
            return str(body.get("reference") or "").strip() or None
    except (httpx.HTTPError, ValueError, AttributeError) as exc:
        log.warning("Status check failed: %s", type(exc).__name__)
    return None


def execute(tool_name: str, args: dict, key: str,
            transport: httpx.BaseTransport | None = None) -> str:
    """Return the service's reference. With no ACTION_URL nothing is called (development)."""
    url = os.getenv("ACTION_URL")
    if not url:
        return ""
    body = json.dumps(args).encode()
    secret = os.getenv("ACTION_SECRET", "")
    with httpx.Client(timeout=10, transport=transport) as client:
        for attempt in range(1, ATTEMPTS + 1):
            timestamp = str(int(time.time()))
            headers = {"Content-Type": "application/json", "Idempotency-Key": key,
                       "X-LangGate-Timestamp": timestamp,
                       "X-LangGate-Signature": sign(secret, timestamp, body)}
            try:
                response = client.post(f"{url.rstrip('/')}/{tool_name}", content=body,
                                       headers=headers)
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:  # nothing was sent
                log.warning("Action attempt %s could not connect: %s", attempt, type(exc).__name__)
                if attempt < ATTEMPTS:
                    time.sleep(attempt)
                continue
            except httpx.HTTPError as exc:  # sent, perhaps received: do not send it again
                log.warning("Action call failed: %s", type(exc).__name__)
                raise ActionError("The action service did not confirm. "
                                  "Check whether the action ran before doing it by hand.")
            if response.is_success:
                try:
                    reference = str(response.json().get("reference") or "").strip()
                except (ValueError, AttributeError):
                    reference = ""
                if not reference:  # a 200 alone is not proof that anything happened
                    raise ActionError("The action service answered without a reference. "
                                      "Check whether the action ran before doing it by hand.")
                return reference
            # These answers, and any server error, can follow an action that did run.
            if response.status_code >= 500 or response.status_code in (408, 409, 425):
                raise ActionError(f"The action service did not confirm (HTTP {response.status_code}). "
                                  "Check whether the action ran before doing it by hand.")
            raise ActionRefused(f"The action service refused it (HTTP {response.status_code})")
    raise ActionUnreachable("The action service could not be reached, so nothing was sent.")
