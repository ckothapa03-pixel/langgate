"""Encrypts values that must be read back, such as two-step login keys.

Set MFA_KEY (32+ random characters). Without it, as in development, values are stored as
they are. Changing or losing MFA_KEY means those users must set up two-step login again.
"""
import base64
import hashlib
import os

from cryptography.fernet import Fernet, InvalidToken

PREFIX = "enc:"


def _box() -> Fernet | None:
    key = os.getenv("MFA_KEY", "")
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(key.encode()).digest())) if key else None


def encrypt(value: str) -> str:
    box = _box()
    return PREFIX + box.encrypt(value.encode()).decode() if box else value


def decrypt(value: str) -> str | None:
    """None when the value cannot be read, so the caller can refuse cleanly."""
    if not value.startswith(PREFIX):
        return value
    box = _box()
    if not box:
        return None
    try:
        return box.decrypt(value[len(PREFIX):].encode()).decode()
    except InvalidToken:
        return None
