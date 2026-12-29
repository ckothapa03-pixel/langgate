import asyncio
import hashlib
import json
import re
import uuid
from contextlib import asynccontextmanager
from contextvars import ContextVar

from sqlalchemy import func, select

from . import tenant
from .db import AuditLog, now_iso

GENESIS = "0" * 64
FIELDS = ("request_id", "thread_id", "event_type", "actor_id",
          "before_state", "after_state", "reason", "created_at")
# About the caller. Empty for background work such as expiry.
client_ip: ContextVar[str | None] = ContextVar("client_ip", default=None)
user_agent: ContextVar[str | None] = ContextVar("user_agent", default=None)
actor_role: ContextVar[str | None] = ContextVar("actor_role", default=None)
correlation_id: ContextVar[str | None] = ContextVar("correlation_id", default=None)
EXTRAS = ("ip_address", "user_agent", "actor_role")
_lock = asyncio.Lock()  # covers one process; PostgreSQL also takes a lock


def with_extras(record: dict, extras: dict) -> dict:
    # Hashed only when present, so records written before these columns still verify.
    return {**record, **{k: v for k, v in extras.items() if v}}


class Caller:
    """Remembers who is calling, and gives each request an ID that also appears in logs."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope.get("headers", [])}
        given = headers.get("x-request-id", "")
        request_id = given if re.fullmatch(r"[A-Za-z0-9-]{8,64}", given) else str(uuid.uuid4())
        client = scope.get("client")
        tokens = [(var, var.set(value)) for var, value in (
            (client_ip, client[0] if client else None),
            (user_agent, headers.get("user-agent", "")[:256] or None),
            (actor_role, None),
            (correlation_id, request_id))]

        async def send_with_id(message):
            if message["type"] == "http.response.start":
                message["headers"] = [*message.get("headers", []),
                                      (b"x-request-id", request_id.encode())]
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            for var, token in tokens:
                var.reset(token)


def compute_hash(prev_hash: str, record: dict) -> str:
    canonical = json.dumps(record, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(f"{prev_hash}|{canonical}".encode()).hexdigest()


async def add(db, *, request_id, thread_id, event_type, actor_id,
              before_state=None, after_state=None, reason=None) -> int:
    """Add a record to the caller's transaction. Use inside `transaction()`, then commit."""
    if db.bind.dialect.name == "postgresql":
        # Held until commit, so several API replicas cannot fork the chain.
        await db.execute(select(func.pg_advisory_xact_lock(4821)))
    await db.flush()  # the caller's pending rows belong to its organization, not to SYSTEM
    with tenant.system():  # one chain for the whole installation
        last = await db.scalar(select(AuditLog).order_by(AuditLog.seq_id.desc()).limit(1))
    prev = last.record_hash if last else GENESIS
    record = dict(request_id=request_id, thread_id=thread_id, event_type=event_type,
                  actor_id=actor_id, before_state=before_state,
                  after_state=after_state, reason=reason, created_at=now_iso())
    if actor_id != "SYSTEM":
        record = with_extras(record, {"ip_address": client_ip.get(),
                                      "user_agent": user_agent.get(),
                                      "actor_role": actor_role.get()})
    owner = tenant.org()
    # Hashed for later organizations only, so records from before organizations still verify.
    hashed = record if owner == tenant.DEFAULT else {**record, "org_id": owner}
    row = AuditLog(**record, org_id=owner, prev_hash=prev, record_hash=compute_hash(prev, hashed))
    db.add(row)
    await db.flush()
    return row.seq_id


@asynccontextmanager
async def transaction(sessions):
    """A change and its audit record are saved together, or not at all."""
    async with _lock, sessions() as db:
        yield db


async def append(sessions, **record) -> int:
    async with transaction(sessions) as db:
        seq_id = await add(db, **record)
        await db.commit()
        return seq_id


async def verify(sessions) -> dict:
    async with sessions() as db:
        with tenant.system():
            rows = (await db.scalars(select(AuditLog).order_by(AuditLog.seq_id))).all()
    prev = GENESIS
    for row in rows:
        record = with_extras({f: getattr(row, f) for f in FIELDS},
                             {f: getattr(row, f) for f in EXTRAS})
        if row.org_id != tenant.DEFAULT:
            record["org_id"] = row.org_id
        if row.prev_hash != prev or row.record_hash != compute_hash(prev, record):
            return {"valid": False, "broken_at_seq_id": row.seq_id}
        prev = row.record_hash
    return {"valid": True, "records": len(rows)}
