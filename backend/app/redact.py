"""Removes common personal details from complaint text.

Pattern matching only: it does not catch names, addresses or details written in words.
"""
import re

# Order matters: longer numbers first. A number joined to letters (CSO-98765) is left alone.
PATTERNS = [
    ("email", r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"),
    ("card number", r"(?<![\w-])(?:\d[ -]?){12,18}\d(?![\w-])"),
    ("Aadhaar number", r"(?<![\w-])\d{4}[ -]?\d{4}[ -]?\d{4}(?![\w-])"),
    ("phone number", r"(?<![\w-])(?:\+?91[ -]?|0)?[6-9]\d{4}[ -]?\d{5}(?![\w-])"),
    ("PAN", r"\b[A-Za-z]{5}\d{4}[A-Za-z]\b"),
]


def redact(text: str) -> str:
    for label, pattern in PATTERNS:
        text = re.sub(pattern, f"[{label} removed]", text)
    return text
