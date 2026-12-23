import asyncio
import hashlib
import json

from sqlalchemy import func, select

from .db import AuditLog, now_iso

GENESIS = "0" * 64
FIELDS = ("request_id", "thread_id", "event_type", "actor_id",
          "before_state", "after_state", "reason", "created_at")
_lock = asyncio.Lock()  # covers one process; PostgreSQL also takes a lock


def compute_hash(prev_hash: str, record: dict) -> str:
    canonical = json.dumps(record, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(f"{prev_hash}|{canonical}".encode()).hexdigest()


async def append(sessions, *, request_id, thread_id, event_type, actor_id,
                 before_state=None, after_state=None, reason=None) -> int:
    async with _lock, sessions() as db:
        if db.bind.dialect.name == "postgresql":
            # Held until commit, so several API replicas cannot fork the chain.
            await db.execute(select(func.pg_advisory_xact_lock(4821)))
        last = await db.scalar(select(AuditLog).order_by(AuditLog.seq_id.desc()).limit(1))
        prev = last.record_hash if last else GENESIS
        record = dict(request_id=request_id, thread_id=thread_id, event_type=event_type,
                      actor_id=actor_id, before_state=before_state,
                      after_state=after_state, reason=reason, created_at=now_iso())
        row = AuditLog(**record, prev_hash=prev, record_hash=compute_hash(prev, record))
        db.add(row)
        await db.commit()
        return row.seq_id


async def verify(sessions) -> dict:
    async with sessions() as db:
        rows = (await db.scalars(select(AuditLog).order_by(AuditLog.seq_id))).all()
    prev = GENESIS
    for row in rows:
        record = {f: getattr(row, f) for f in FIELDS}
        if row.prev_hash != prev or row.record_hash != compute_hash(prev, record):
            return {"valid": False, "broken_at_seq_id": row.seq_id}
        prev = row.record_hash
    return {"valid": True, "records": len(rows)}
