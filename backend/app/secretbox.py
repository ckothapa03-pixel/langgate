"""Encrypts values that must be read back, such as two-step login keys.

Set MFA_KEY (32+ random characters). Without it, as in development, values are stored as
they are. To change the key, put the new one in MFA_KEY and the old one in MFA_KEY_OLD, then
restart: stored values are re-encrypted, after which MFA_KEY_OLD can be removed. Losing the
key means those users must set up two-step login again.
"""
import base64
import hashlib
import os

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select, update

from . import tenant
from .db import Account

PREFIX = "enc:"


def _fernet(key: str) -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(key.encode()).digest()))


def _box() -> Fernet | None:
    key = os.getenv("MFA_KEY", "")
    return _fernet(key) if key else None


def _old_boxes() -> list[Fernet]:
    return [_fernet(k.strip()) for k in os.getenv("MFA_KEY_OLD", "").split(",") if k.strip()]


def encrypt(value: str) -> str:
    box = _box()
    return PREFIX + box.encrypt(value.encode()).decode() if box else value


def decrypt(value: str) -> str | None:
    """None when the value cannot be read, so the caller can refuse cleanly."""
    if not value.startswith(PREFIX):
        return value
    for box in filter(None, [_box(), *_old_boxes()]):
        try:
            return box.decrypt(value[len(PREFIX):].encode()).decode()
        except InvalidToken:
            continue
    return None


def _current(value: str) -> bool:
    if not value.startswith(PREFIX):
        return False
    try:
        _box().decrypt(value[len(PREFIX):].encode())
        return True
    except InvalidToken:
        return False


async def upgrade_stored(sessions) -> int:
    with tenant.system():
        return await _upgrade_stored(sessions)


async def _upgrade_stored(sessions) -> int:
    """Encrypt values saved as plain text, or under an old key, with the current key."""
    if not _box():
        return 0
    changed = 0
    async with sessions() as db:
        rows = (await db.execute(select(Account.username, Account.totp_secret)
                                 .where(Account.totp_secret.is_not(None)))).all()
        for username, stored in rows:
            plain = None if _current(stored) else decrypt(stored)
            if plain:
                result = await db.execute(
                    update(Account)
                    .where(Account.username == username, Account.totp_secret == stored)
                    .values(totp_secret=encrypt(plain)))
                changed += result.rowcount
        await db.commit()
    return changed
