"""Removes common personal details from complaint text.

Pattern matching only: it does not catch names, addresses or details written in words.
"""
import importlib
import logging
import os
import re

# Order matters: longer numbers first. A number joined to letters (CSO-98765) is left alone.
PATTERNS = [
    ("email", r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"),
    ("card number", r"(?<![\w-])(?:\d[ -]?){12,18}\d(?![\w-])"),
    ("Aadhaar number", r"(?<![\w-])\d{4}[ -]?\d{4}[ -]?\d{4}(?![\w-])"),
    ("social security number", r"(?<![\w-])\d{3}-\d{2}-\d{4}(?![\w-])"),
    ("UPI ID", r"[\w.-]{2,}@(?:ok\w+|ybl|ibl|axl|upi|paytm|apl)\b"),
    ("phone number", r"(?<![\w-])(?:\+?91[ -]?|0)?[6-9]\d{4}[ -]?\d{5}(?![\w-])"),
    ("PAN", r"\b[A-Za-z]{5}\d{4}[A-Za-z]\b"),
]


def hook():
    """Your own detector, such as a Presidio wrapper: REDACT_HOOK=package.module:function."""
    name = os.getenv("REDACT_HOOK")
    if not name:
        return None
    module, _, function = name.partition(":")
    return getattr(importlib.import_module(module), function)


def redact(text: str) -> str:
    for label, pattern in PATTERNS:
        text = re.sub(pattern, f"[{label} removed]", text)
    extra = hook()
    return extra(text) if extra else text


class RedactLogs(logging.Filter):
    """Removes the same details from log messages and their arguments."""

    def filter(self, record: logging.LogRecord) -> bool:
        # Arguments are cleaned one by one: uvicorn's access log needs to keep them.
        if isinstance(record.msg, str):
            record.msg = redact(record.msg) if not record.args else record.msg
        if isinstance(record.args, tuple):
            record.args = tuple(redact(a) if isinstance(a, str) else a for a in record.args)
        return True
