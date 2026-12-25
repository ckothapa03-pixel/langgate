"""Business rules that admins can change while the app is running.

policies.json only provides the starting values; after that the database is used.
"""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from . import audit, guardrails
from .auth import require
from .db import Policy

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
        existing = set(await db.scalars(select(Policy.tool_name)))
        db.add_all(Policy(tool_name=tool, rules=rules)
                   for tool, rules in defaults.items() if tool not in existing)
        await db.commit()


async def load(sessions) -> dict:
    # Read on every decision, so a change applies at once on every API instance.
    async with sessions() as db:
        return {p.tool_name: p.rules for p in await db.scalars(select(Policy))}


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
        row = await db.get(Policy, tool_name)
        before = row.rules if row else []
        if row:
            row.rules = rules
        else:
            db.add(Policy(tool_name=tool_name, rules=rules))
        await db.commit()
    await audit.append(sessions, request_id=tool_name, thread_id="policies",
                       event_type="POLICY_UPDATED", actor_id=admin,
                       before_state=before, after_state=rules)
    return {"tool_name": tool_name, "rules": rules}
