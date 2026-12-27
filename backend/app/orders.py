"""Looks up an order before anything is queued or approved.

Set ORDER_SERVICE_URL to your order system. It is called as GET <url>/orders/<order number>,
signed like an action, and answers with amount_paid and currency (customer, product,
purchased_on and warranty_until are optional). 404 means there is no such order.
With no URL the check is off (local development only).
"""
import logging
import os
import re
import time
from datetime import date

import httpx

from .guardrails import exact
from .notify import sign

ORDER_NUMBER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
TEXT_FIELDS = ("customer", "product", "purchased_on", "warranty_until")
log = logging.getLogger("langgate.orders")


class OrderServiceDown(RuntimeError):
    pass


def enabled() -> bool:
    return bool(os.getenv("ORDER_SERVICE_URL"))


def lookup(order_id: str, transport: httpx.BaseTransport | None = None) -> dict | None:
    """The order, or None if there is no such order."""
    if not ORDER_NUMBER.fullmatch(order_id):
        return None
    path = f"/orders/{order_id}"
    timestamp = str(int(time.time()))
    headers = {"X-LangGate-Timestamp": timestamp,
               "X-LangGate-Signature": sign(os.getenv("ACTION_SECRET", ""), timestamp, path.encode())}
    try:
        with httpx.Client(timeout=5, transport=transport) as client:
            response = client.get(os.environ["ORDER_SERVICE_URL"].rstrip("/") + path, headers=headers)
        if response.status_code == 404:
            return None
        response.raise_for_status()
        data = response.json()
        order = {"amount_paid": float(data["amount_paid"]), "currency": str(data["currency"])}
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        log.warning("Order lookup failed: %s", type(exc).__name__)
        raise OrderServiceDown("The order service did not answer properly. Try again shortly.") from exc
    order.update({k: str(data[k])[:120] for k in TEXT_FIELDS if data.get(k)})
    if "warranty_until" in order:
        order["in_warranty"] = order["warranty_until"] >= date.today().isoformat()
    return order


def problems(order: dict | None, order_id: str, values: dict) -> list[dict]:
    """Field errors, in the same shape as the guardrails."""
    if order is None:
        return [{"field": "order_id", "error": f"There is no order {order_id}"}]
    errors = []
    amount = values.get("refund_amount", values.get("proposed_amount"))
    if amount is not None:
        if order["currency"] != values.get("currency", "INR"):
            errors.append({"field": "currency", "error": f"The order was paid in {order['currency']}"})
        elif exact(amount) > exact(order["amount_paid"]):
            errors.append({"field": "refund_amount",
                           "error": f"cannot be more than the {order['amount_paid']:.2f} paid for this order"})
    return errors
