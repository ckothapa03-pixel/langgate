"""Carries out an approved action by calling your payment or shipping service.

Every call carries the same Idempotency-Key for the same case, including retries.
Your service must ignore a key it has already handled: that is what stops a
second refund after a timeout or a crash.
"""
import json
import logging
import os
import time

import httpx

from .notify import sign

ATTEMPTS = 3
log = logging.getLogger("langgate.actions")


class ActionError(RuntimeError):
    """The outcome is unknown: the action may or may not have happened."""


class ActionRefused(ActionError):
    """The service said no, so nothing happened."""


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
                if response.is_success:
                    try:
                        reference = str(response.json().get("reference") or "").strip()
                    except (ValueError, AttributeError):
                        reference = ""
                    if not reference:  # a 200 alone is not proof that anything happened
                        raise ActionError("The action service answered without a reference. "
                                          "Check whether the action ran before doing it by hand.")
                    return reference
                if response.status_code < 500:  # a clear "no": retrying will not help
                    # These answers can follow an action that did run, or that is still running.
                    if response.status_code in (408, 409, 425):
                        raise ActionError(f"The action service is unsure (HTTP {response.status_code})")
                    raise ActionRefused(f"The action service refused it (HTTP {response.status_code})")
                log.warning("Action attempt %s got HTTP %s", attempt, response.status_code)
            except httpx.HTTPError as exc:
                log.warning("Action attempt %s failed: %s", attempt, type(exc).__name__)
            if attempt < ATTEMPTS:
                time.sleep(attempt)
    raise ActionError("The action service did not confirm. "
                      "Check whether the action ran before doing it by hand.")
