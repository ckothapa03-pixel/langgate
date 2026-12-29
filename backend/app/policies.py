"""Business rules that admins can change while the app is running.

policies.json only provides the starting values; after that the database is used.
"""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from . import tenant
from . import audit, guardrails
from .auth import require
from .db import Policy, PolicyVersion

# The number fields that rules may apply to, for each tool.
FIELDS = {"issue_refund": ["refund_amount"], "send_replacement": ["quantity"]}
router = APIRouter(prefix="/api/v1/policies", tags=["Policies"])


class Rule(BaseModel):
    field: str
    rule: Literal["max", "max_increase_percent", "admin_above", "finance_above"]
    value: float = Field(ge=0, le=1_000_000, allow_inf_nan=False)


class Rules(BaseModel):
    rules: list[Rule] = Field(max_length=20)


async def seed(sessions):
    """Copy the starting rules from the file for any tool that has none yet."""
    defaults = guardrails.load_policies()
    async with sessions() as db:
        current = {p.tool_name: p.rules for p in await db.scalars(select(Policy))}
        for tool, rules in defaults.items():
            if tool not in current:
                db.add(Policy(tool_name=tool, rules=rules))
                current[tool] = rules
        versioned = set(await db.scalars(select(PolicyVersion.tool_name)))
        db.add_all(PolicyVersion(tool_name=tool, rules=rules, changed_by="SYSTEM")
                   for tool, rules in current.items() if tool not in versioned)
        await db.commit()


async def load_versioned(sessions) -> tuple[dict, dict]:
    """The rules in force and their version numbers, read from the same rows."""
    latest = select(func.max(PolicyVersion.id)).group_by(PolicyVersion.tool_name)
    async with sessions() as db:
        rows = (await db.scalars(select(PolicyVersion).where(PolicyVersion.id.in_(latest)))).all()
    return {r.tool_name: r.rules for r in rows}, {r.tool_name: r.id for r in rows}


async def load(sessions) -> dict:
    # Read on every decision, so a change applies at once on every API instance.
    return (await load_versioned(sessions))[0]


@router.get("/{tool_name}/history")
async def policy_history(tool_name: str, request: Request,
                         admin: str = Depends(require("ADMIN", "AUDITOR"))):
    async with request.app.state.sessions() as db:
        rows = await db.scalars(select(PolicyVersion).where(PolicyVersion.tool_name == tool_name)
                                .order_by(PolicyVersion.id.desc()).limit(50))
        return [{"version": r.id, "rules": r.rules, "changed_by": r.changed_by,
                 "created_at": r.created_at} for r in rows]


@router.get("")
async def list_policies(request: Request, admin: str = Depends(require("ADMIN"))):
    current = await load(request.app.state.sessions)
    return [{"tool_name": tool, "fields": fields, "rules": current.get(tool, [])}
            for tool, fields in FIELDS.items()]


@router.put("/{tool_name}")
async def update_policy(tool_name: str, body: Rules, request: Request,
                        admin: str = Depends(require("ADMIN"))):
    if tool_name not in FIELDS:
        raise HTTPException(404, "Unknown tool")
    if any(r.field not in FIELDS[tool_name] for r in body.rules):
        raise HTTPException(422, f"Rules for {tool_name} can use: {', '.join(FIELDS[tool_name])}")
    sessions = request.app.state.sessions
    rules = [r.model_dump() for r in body.rules]
    async with sessions() as db:
        row = await db.get(Policy, (tenant.org(), tool_name))
        before = row.rules if row else []
        if row:
            row.rules = rules
        else:
            db.add(Policy(tool_name=tool_name, rules=rules))
        db.add(PolicyVersion(tool_name=tool_name, rules=rules, changed_by=admin))
        await db.commit()
    await audit.append(sessions, request_id=tool_name, thread_id="policies",
                       event_type="POLICY_UPDATED", actor_id=admin,
                       before_state=before, after_state=rules)
    return {"tool_name": tool_name, "rules": rules}
