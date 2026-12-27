"""Two-step login with an authenticator app (TOTP, RFC 6238) and one-time recovery codes."""
import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

from sqlalchemy import or_, update

from . import secretbox
from .db import Account

STEP = 30
RECOVERY_CODES = 8


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode()


def code_at(secret: str, step: int) -> str:
    digest = hmac.new(base64.b32decode(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return f"{number % 1_000_000:06d}"


def matching_step(secret: str, code: str, now: float | None = None) -> int | None:
    """The time step the code belongs to. One step either side allows for clock drift."""
    current = int((time.time() if now is None else now) // STEP)
    for step in (current - 1, current, current + 1):
        if hmac.compare_digest(code_at(secret, step).encode(), code.encode()):
            return step
    return None


def otpauth_url(username: str, secret: str) -> str:
    return f"otpauth://totp/LangGate:{quote(username)}?secret={secret}&issuer=LangGate"


def clean(code: str) -> str:
    return code.replace(" ", "").replace("-", "").lower()


def hashed(code: str) -> str:
    return hashlib.sha256(clean(code).encode()).hexdigest()


def new_recovery_codes() -> list[str]:
    return [f"{secrets.token_hex(4)}-{secrets.token_hex(4)}" for _ in range(RECOVERY_CODES)]


async def use_code(sessions, row: Account, code: str) -> bool:
    """Accept an app code or a recovery code, each only once, even if sent twice at once."""
    code = clean(code)
    secret = secretbox.decrypt(row.totp_secret)
    step = (matching_step(secret, code)
            if secret and len(code) == 6 and code.isdigit() else None)
    if step is not None:
        change = (update(Account)
                  .where(Account.username == row.username,
                         or_(Account.totp_last_step.is_(None), Account.totp_last_step < step))
                  .values(totp_last_step=step))
    else:
        left = (row.recovery_codes or "").split(",")
        if hashed(code) not in left:
            return False
        left.remove(hashed(code))
        change = (update(Account)
                  .where(Account.username == row.username,
                         Account.recovery_codes == row.recovery_codes)
                  .values(recovery_codes=",".join(left)))
    async with sessions() as db:
        result = await db.execute(change)
        await db.commit()
    return result.rowcount == 1
