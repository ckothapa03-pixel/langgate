"""Other agents send their actions here for approval.

An agent signs in with a key an admin created. It can submit actions and read their
decisions, and nothing else: it can never approve. LangGate records the decision and the
agent carries the action out itself.
"""
import hashlib
import math
import re
import secrets
import time
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError

from . import audit, events, stop, submissions, tenant
from .auth import require
from .db import AgentAction, AgentKey, ExecutionAttempt, HITLRequest, now_iso

MAX_PENDING = 100  # per agent, so a runaway agent cannot bury the queue
FIELD_NAME = re.compile(r"[a-z][a-z0-9_]{0,40}")
router = APIRouter(prefix="/api/v1", tags=["Agents"])
bearer = HTTPBearer(auto_error=False)


Risk = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
LEVELS = ("LOW", "MEDIUM", "HIGH", "CRITICAL")


class NewAgent(BaseModel):
    name: str = Field(pattern=r"^[a-z][a-z0-9_-]{2,30}$")
    min_risk: Risk = "HIGH"


class Floor(BaseModel):
    min_risk: Risk


class Limits(BaseModel):
    tools: list[str] = Field(default_factory=list, max_length=50)  # empty: every tool
    expires_in_days: int | None = Field(default=None, ge=1, le=365)  # empty: no expiry


class Submission(BaseModel):
    external_id: str = Field(pattern=r"^[A-Za-z0-9._:-]{1,128}$")  # the agent's own id; safe to resend
    tool_name: str = Field(pattern=r"^[a-z][a-z0-9_]{1,40}$")
    summary: str = Field(min_length=3, max_length=200)
    args: dict
    editable_fields: list[str] = Field(default_factory=list, max_length=20)
    risk_level: Risk = "HIGH"
    reason: str = Field(default="", max_length=1000)


class Report(BaseModel):
    succeeded: bool
    reference: str = Field(default="", max_length=128)


def schema_for(args: dict) -> dict:
    """Built from the values, so no schema supplied by an agent is ever evaluated."""
    if not 1 <= len(args) <= 20:
        raise HTTPException(422, "Send between 1 and 20 values in args")
    properties = {}
    for name, value in args.items():
        if not FIELD_NAME.fullmatch(name):
            raise HTTPException(422, f"Invalid field name: {name[:40]}")
        if isinstance(value, bool):
            kind = {"type": "boolean"}
        elif isinstance(value, (int, float)) and math.isfinite(value):
            kind = {"type": "number"}
        elif isinstance(value, str) and len(value) <= 500:
            kind = {"type": "string", "maxLength": 500}
        elif (isinstance(value, list) and len(value) <= 20
              and all(isinstance(x, str) and len(x) <= 200 for x in value)):
            kind = {"type": "array", "items": {"type": "string", "maxLength": 200}, "maxItems": 20}
        else:
            raise HTTPException(422, f"{name}: use text, a number, true/false or a list of text")
        properties[name] = {**kind, "title": name.replace("_", " ").title()}
    return {"type": "object", "properties": properties, "required": list(args),
            "additionalProperties": False}


def new_key() -> tuple[str, str]:
    key = "lg_" + secrets.token_urlsafe(32)
    return key, hashlib.sha256(key.encode()).hexdigest()


async def agent_auth(request: Request,
                     creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> str:
    if creds:
        digest = hashlib.sha256(creds.credentials.encode()).hexdigest()
        async with request.app.state.sessions() as db:
            with tenant.system():  # the key says which organization is calling
                row = await db.scalar(select(AgentKey).where(AgentKey.key_hash == digest,
                                                             AgentKey.active))
        if row and row.expires_at is not None and row.expires_at <= time.time():
            raise HTTPException(401, "This agent key has expired")
        if row:
            tenant.current.set(row.org_id)
            return row.name
    raise HTTPException(401, "Unknown or disabled agent key")


async def record(request: Request, event: str, admin: str, name: str):
    await audit.append(request.app.state.sessions, request_id=name, thread_id="agents",
                       event_type=event, actor_id=admin)


def effective_state(agent: AgentKey) -> str:
    """What happens if this key is used now, in the order the server refuses it."""
    if not agent.active:
        return "disabled"
    if agent.expires_at is not None and agent.expires_at <= time.time():
        return "expired"
    return "stopped" if agent.stopped else "active"


@router.get("/agents")
async def list_agents(request: Request, admin: str = Depends(require("ADMIN"))):
    async with request.app.state.sessions() as db:
        return [{"name": a.name, "active": a.active, "created_by": a.created_by,
                 "created_at": a.created_at, "min_risk": a.min_risk,
                 "expires_at": a.expires_at, "tools": a.tools or [], "stopped": a.stopped,
                 "state": effective_state(a)}
                for a in await db.scalars(select(AgentKey).order_by(AgentKey.name))]


@router.post("/agents", status_code=201)
async def create_agent(body: NewAgent, request: Request, admin: str = Depends(require("ADMIN"))):
    key, digest = new_key()
    async with request.app.state.sessions() as db:
        db.add(AgentKey(name=body.name, key_hash=digest, created_by=admin,
                        min_risk=body.min_risk))
        try:
            await db.commit()
        except IntegrityError:
            raise HTTPException(409, "An agent with that name already exists")
    await record(request, "AGENT_CREATED", admin, body.name)
    return {"name": body.name, "key": key}  # shown once; only its hash is stored


async def change(request: Request, name: str, values: dict):
    async with request.app.state.sessions() as db:
        result = await db.execute(update(AgentKey).where(AgentKey.name == name).values(**values))
        await db.commit()
    if result.rowcount != 1:
        raise HTTPException(404, "Agent not found")


@router.post("/agents/{name}/min-risk", status_code=204)
async def set_floor(name: str, body: Floor, request: Request,
                    admin: str = Depends(require("ADMIN"))):
    """The agent may rate an action higher than this, never lower."""
    await change(request, name, {"min_risk": body.min_risk})
    await record(request, f"AGENT_RISK_{body.min_risk}", admin, name)


@router.put("/agents/{name}/limits", status_code=204)
async def set_limits(name: str, body: Limits, request: Request,
                     admin: str = Depends(require("ADMIN"))):
    """Which tools this key may send, and when it stops working."""
    if any(not re.fullmatch(r"[a-z][a-z0-9_]{1,40}", tool) for tool in body.tools):
        raise HTTPException(422, "Use tool names such as issue_credit")
    # Only what was sent is changed, so each screen can save its own setting.
    values, days = {}, body.expires_in_days
    if "tools" in body.model_fields_set:
        values["tools"] = sorted(set(body.tools)) or None
    if "expires_in_days" in body.model_fields_set:
        values |= {"key_days": days, "expires_at": time.time() + days * 86400 if days else None}
    if values:
        await change(request, name, values)
    await record(request, "AGENT_LIMITS", admin, name)


@router.post("/agents/{name}/new-key")
async def replace_key(name: str, request: Request, admin: str = Depends(require("ADMIN"))):
    key, digest = new_key()
    async with request.app.state.sessions() as db:
        days = await db.scalar(select(AgentKey.key_days).where(AgentKey.name == name))
    values = {"key_hash": digest}  # a disabled or stopped agent stays that way
    if days:  # a new key gets the full lifetime again
        values["expires_at"] = time.time() + days * 86400
    await change(request, name, values)
    await record(request, "AGENT_KEY_REPLACED", admin, name)
    return {"name": name, "key": key}


@router.post("/agents/{name}/disable", status_code=204)
async def disable(name: str, request: Request, admin: str = Depends(require("ADMIN"))):
    await change(request, name, {"active": False})
    await record(request, "AGENT_DISABLED", admin, name)


@router.post("/agents/{name}/enable", status_code=204)
async def enable(name: str, request: Request, admin: str = Depends(require("ADMIN"))):
    await change(request, name, {"active": True})
    await record(request, "AGENT_ENABLED", admin, name)


class Emergency(BaseModel):
    names: list[str] = Field(min_length=1, max_length=200)
    stop: bool
    reason: str = Field(min_length=1, max_length=500)


@router.post("/agents-emergency")
async def emergency(body: Emergency, request: Request, admin: str = Depends(require("ADMIN"))):
    """Stop or resume chosen agents. A call already dispatched cannot be recalled."""
    reason, names = body.reason.strip(), sorted(set(body.names))
    if not reason:
        raise HTTPException(422, "A reason is required")
    sessions = request.app.state.sessions
    async with audit.transaction(sessions) as db:
        found = await db.execute(update(AgentKey).where(AgentKey.name.in_(names))
                                 .values(stopped=body.stop))
        if found.rowcount != len(names):
            raise HTTPException(404, "Agent not found")
        for name in names:
            await audit.add(db, request_id=name, thread_id="agents",
                            event_type="AGENT_STOPPED" if body.stop else "AGENT_RESUMED",
                            actor_id=admin, reason=reason)
        await db.commit()
    await events.publish(request.app.state.broker, "SYSTEM_CHANGED", "system")
    return {"agents": names, "stopped": body.stop}


async def stopped(sessions, agent: str) -> bool:
    async with sessions() as db:
        return bool(await db.scalar(select(AgentKey.stopped).where(AgentKey.name == agent)))


async def latest(db, thread_id: str) -> HITLRequest | None:
    return await db.scalar(select(HITLRequest).where(HITLRequest.thread_id == thread_id)
                           .order_by(HITLRequest.created_at.desc()).limit(1))


@router.post("/agent/actions", status_code=201)
async def submit(body: Submission, request: Request, response: Response,
                 agent: str = Depends(agent_auth)):
    sessions = request.app.state.sessions
    async with sessions() as db:
        allowed = await db.scalar(select(AgentKey.tools).where(AgentKey.name == agent))
    if allowed and body.tool_name not in allowed:
        raise HTTPException(403, f"This agent key may not send {body.tool_name}")
    schema = schema_for(body.args)
    if set(body.editable_fields) - set(body.args):
        raise HTTPException(422, "editable_fields must be names from args")
    tool = f"{agent}.{body.tool_name}"
    asked = submissions.fingerprint(
        tool=tool, args=body.args, editable_fields=body.editable_fields,
        risk_level=body.risk_level, summary=body.summary, reason=body.reason)
    mine = submissions.mine(agent, body.external_id)

    async with sessions() as db:
        pending = await db.scalar(select(func.count()).select_from(HITLRequest).where(
            HITLRequest.created_by == f"agent:{agent}", HITLRequest.status == "PENDING"))
        known = await db.scalar(select(AgentAction).where(*mine))
        floor = await db.scalar(select(AgentKey.min_risk).where(AgentKey.name == agent))
        if known:
            row = await latest(db, known.thread_id)
            # Rows from before migration 0024 have no fingerprint: compare what they kept.
            if (known.fingerprint != asked if known.fingerprint else
                    row is not None and (row.tool_name, row.proposed_args) != (tool, body.args)):
                raise HTTPException(409, "This external_id was used for a different action")
            if row:
                response.status_code = 200
                return {"external_id": body.external_id, "request_id": row.id, "status": row.status}
            if not known.fingerprint:
                if time.time() - known.created_at < submissions.LEASE:
                    raise HTTPException(409, "This action is still being created")
                await db.execute(delete(AgentAction).where(*mine))  # left behind before 0024
                await db.commit()
                known = None
        if await stop.active(sessions):
            raise HTTPException(423, stop.MESSAGE)
        if await stopped(sessions, agent):
            raise HTTPException(423, "This agent is stopped by an admin")

    if known:  # accepted before but never finished: finish that one
        lease = await submissions.claim(sessions, agent, body.external_id)
        if not lease:
            raise HTTPException(409, "This action is still being created")
    else:
        if pending >= MAX_PENDING:
            raise HTTPException(429, "Too many actions are already waiting")
        lease = time.time() + submissions.LEASE
        external = {"tool_name": tool, "summary": f"{agent}: {body.summary}", "args": body.args,
                    "schema": schema, "editable_fields": body.editable_fields,
                    "risk_level": max(body.risk_level, floor, key=LEVELS.index), "agent": agent,
                    "reason": body.reason}
        async with sessions() as db:
            db.add(AgentAction(
                agent=agent, external_id=body.external_id, thread_id=f"agt_{secrets.token_hex(8)}",
                created_at=time.time(), fingerprint=asked, payload=external,
                request_id=str(uuid.uuid4()), lease_until=lease, attempts=1))
            try:
                await db.commit()
            except IntegrityError:
                raise HTTPException(409, "This action is still being created")

    made = await submissions.complete(request.app.state, agent, body.external_id, lease)
    return {"external_id": body.external_id, "request_id": made["request_id"],
            "status": made["status"]}


async def find(request: Request, agent: str, external_id: str) -> tuple[AgentAction, HITLRequest]:
    async with request.app.state.sessions() as db:
        action = await db.get(AgentAction, (tenant.org(), agent, external_id))
        row = await latest(db, action.thread_id) if action else None
    if not row:
        raise HTTPException(404, "No such action")
    return action, row


@router.get("/agent/actions/{external_id}")
async def status(external_id: str, request: Request, agent: str = Depends(agent_auth)):
    action, row = await find(request, agent, external_id)
    approved = row.status in ("APPROVED", "EDITED")
    state = "PENDING" if row.status == "RESUMING" else row.status
    if approved and (await stop.active(request.app.state.sessions)
                     or await stopped(request.app.state.sessions, agent)):
        approved, state = False, "STOPPED"  # the SDK keeps waiting until the stop is lifted
    # Once an outcome is recorded, by anyone, the action must not be carried out again.
    may_execute = (approved and not action.reported and row.outcome_source is None
                   and row.execution_status not in ("DONE", "FAILED", "UNKNOWN"))
    return {"external_id": external_id, "request_id": row.id, "status": state,
            "execution_status": row.execution_status, "outcome_source": row.outcome_source,
            "may_execute": may_execute,
            # Only values that may be run are handed back, so nothing is run by mistake.
            "args": row.final_args if may_execute else None,
            "reason": row.decision_reason}


@router.post("/agent/actions/{external_id}/done")
async def report(external_id: str, body: Report, request: Request,
                 agent: str = Depends(agent_auth)):
    """What happened when the agent carried out an approved action.

    Recorded once. Sending exactly the same report again is safe.
    """
    action, row = await find(request, agent, external_id)
    if row.status not in ("APPROVED", "EDITED"):
        raise HTTPException(409, "This action is not approved")
    if row.outcome_source == "admin":
        raise HTTPException(409, "An admin already recorded what happened")
    mine = (AgentAction.agent == agent, AgentAction.external_id == external_id)
    async with audit.transaction(request.app.state.sessions) as db:
        result = await db.execute(
            update(AgentAction).where(*mine, AgentAction.reported.is_(False))
            .values(reported=True, succeeded=body.succeeded, reference=body.reference))
        if result.rowcount != 1:
            saved = await db.scalar(select(AgentAction).where(*mine)
                                    .execution_options(populate_existing=True))
            if saved and (saved.succeeded, saved.reference) == (body.succeeded, body.reference):
                return {"recorded": True, "repeat": True}
            raise HTTPException(409, "A different result was already reported")
        await db.execute(update(HITLRequest).where(HITLRequest.id == row.id).values(
            execution_status="DONE" if body.succeeded else "FAILED", outcome_source="agent"))
        finished = now_iso()
        db.add(ExecutionAttempt(request_id=row.id, started_at=finished, finished_at=finished,
                                outcome="DONE" if body.succeeded else "NOT_DONE",
                                note=f"Reported by {agent}" +
                                     (f": {body.reference}" if body.reference else "")))
        await audit.add(db, request_id=row.id, thread_id=row.thread_id,
                        event_type="AGENT_EXECUTED" if body.succeeded else "AGENT_FAILED",
                        actor_id=f"agent:{agent}", reason=body.reference)
        await db.commit()
    await events.publish(request.app.state.broker, "REQUEST_UPDATED", row.id)
    return {"recorded": True, "repeat": False}
