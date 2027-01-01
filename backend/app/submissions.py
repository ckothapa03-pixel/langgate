"""Creating a request so that a failure at any step neither duplicates nor loses it (M0.2).

An agent's action is reserved first: its id, the fingerprint of what was asked, what is needed
to build the request, and the id the request will have. Whoever holds the short lease on that
reservation builds the request: a first try, a retry by the agent, or the background sweep.

The request, its audit record, its alert and the end of the reservation are one commit.
"""
import hashlib
import json
import logging
import time
import uuid

from sqlalchemy import select, update

from . import audit, events, notify, stop, tenant
from .db import AgentAction, AgentKey, HITLRequest

LEASE = 60  # seconds one worker may spend creating before another may take over
MAX_ATTEMPTS = 5  # the sweep then stops; the agent can still retry
LEVELS = ("LOW", "MEDIUM", "HIGH", "CRITICAL")
log = logging.getLogger("langgate.submissions")


class LeaseLost(Exception):
    """Another worker took over this reservation, so this one must not write."""


def highest(*levels: str) -> str:
    return max(levels, key=LEVELS.index)


def _canonical(value):
    """200 and 200.0 are the same request."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, dict):
        return {k: _canonical(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_canonical(v) for v in value]
    return value


def fingerprint(*, tool: str, args: dict, editable_fields: list[str], risk_level: str,
                summary: str, reason: str) -> str:
    """Everything the agent asked for. The same external_id may only ever mean this."""
    asked = {"tool": tool, "args": _canonical(args), "editable_fields": sorted(set(editable_fields)),
             "risk_level": risk_level, "summary": summary, "reason": reason}
    return hashlib.sha256(json.dumps(asked, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


async def save(state, row: HITLRequest, *, event_type: str, actor: str, before=None,
               reason: str | None = None, reservation: tuple = ()):
    """Store a new request with everything that must never be missing from it."""
    row.id = row.id or str(uuid.uuid4())
    async with audit.transaction(state.sessions) as db:
        if reservation:  # first, so the row stays locked until the commit
            ended = await db.execute(update(AgentAction).where(*reservation)
                                     .values(payload=None, lease_until=0))
            if ended.rowcount != 1:
                raise LeaseLost  # leaving without a commit writes nothing
        db.add(row)
        await audit.add(db, request_id=row.id, thread_id=row.thread_id, event_type=event_type,
                        actor_id=actor, before_state=before, after_state=row.proposed_args,
                        reason=reason)  # flushes the row first
        alerting = notify.stage(db, "REQUEST_CREATED", row)
        await db.commit()
    # Only live updates and delivery are left, and neither can lose the request.
    await events.publish(state.broker, "REQUEST_CREATED", row.id)
    if alerting:
        notify.send_soon(state.sessions)


def mine(agent: str, external_id: str) -> tuple:
    return AgentAction.agent == agent, AgentAction.external_id == external_id


def held(agent: str, external_id: str, lease: float) -> tuple:
    """The reservation, only while this lease is still the one on it."""
    return *mine(agent, external_id), AgentAction.lease_until == lease


async def claim(sessions, agent: str, external_id: str) -> float | None:
    """Take over an unfinished reservation. Returns the lease, or nothing if it is held."""
    now = time.time()
    async with sessions() as db:
        result = await db.execute(
            update(AgentAction)
            .where(*mine(agent, external_id), AgentAction.lease_until < now)
            .values(lease_until=now + LEASE, attempts=AgentAction.attempts + 1))
        await db.commit()
    return now + LEASE if result.rowcount == 1 else None


async def complete(state, agent: str, external_id: str, lease: float) -> dict:
    """Build the request for a reservation this caller holds."""
    async with state.sessions() as db:
        action = await db.scalar(select(AgentAction).where(*mine(agent, external_id)))
        floor = await db.scalar(select(AgentKey.min_risk).where(AgentKey.name == agent))
    try:
        external = dict(action.payload or {})
        if external:  # the admin may have raised the minimum since the first try
            external["risk_level"] = highest(external["risk_level"], floor)
        return await state.create_run(state, action.thread_id, {"external": external},
                                      f"agent:{agent}", action.request_id,
                                      reservation=held(agent, external_id, lease))
    except Exception:
        # Keep the reservation, so the id still means the same thing; let a retry start now.
        try:
            async with state.sessions() as db:
                await db.execute(update(AgentAction)
                                 .where(*held(agent, external_id, lease))
                                 .values(lease_until=0))
                await db.commit()
        except Exception:
            log.exception("Could not release a reservation; it frees itself after %ss", LEASE)
        raise


async def _allowed(state, action: AgentAction) -> bool:
    """Whether the agent could still send this today."""
    if await stop.active(state.sessions):
        return False
    async with state.sessions() as db:
        key = await db.scalar(select(AgentKey).where(AgentKey.name == action.agent))
    if not key or not key.active or key.stopped:
        return False
    if key.expires_at is not None and key.expires_at <= time.time():
        return False
    tool = action.payload["tool_name"].removeprefix(f"{action.agent}.")
    return not key.tools or tool in key.tools


async def sweep(state):
    """Finish what an interrupted submission left behind, without waiting for the agent."""
    async with state.sessions() as db:
        with tenant.system():
            left = (await db.scalars(select(AgentAction).where(
                AgentAction.payload.is_not(None), AgentAction.lease_until < time.time(),
                AgentAction.attempts < MAX_ATTEMPTS))).all()
    for action in left:
        try:
            with tenant.use(action.org_id):
                if not await _allowed(state, action):
                    continue
                lease = await claim(state.sessions, action.agent, action.external_id)
                if lease:
                    await complete(state, action.agent, action.external_id, lease)
        except Exception:
            log.exception("Could not finish an interrupted submission (try %s of %s)",
                          action.attempts + 1, MAX_ATTEMPTS)
