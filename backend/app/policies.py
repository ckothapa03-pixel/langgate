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
    enabled: bool = True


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


EDITABLE = ("max", "max_increase_percent", "admin_above", "finance_above")


def check_rules(tool_name: str, rules: list[Rule]):
    if tool_name not in FIELDS:
        raise HTTPException(404, "Unknown tool")
    if any(r.field not in FIELDS[tool_name] for r in rules):
        raise HTTPException(422, f"Rules for {tool_name} can use: {', '.join(FIELDS[tool_name])}")
    if len({(r.field, r.rule) for r in rules}) != len(rules):
        raise HTTPException(422, "Each rule can be set only once")
    on = {(r.field, r.rule): r.value for r in rules if r.enabled}
    for field in FIELDS[tool_name]:
        finance, admin = on.get((field, "finance_above")), on.get((field, "admin_above"))
        if finance is not None and admin is not None and finance > admin:
            raise HTTPException(422, "The finance approver threshold cannot be above the "
                                     "admin threshold")


def not_editable(tool_name: str, rules: list[dict]) -> list[dict]:
    """Rules the editor cannot show. Saving must never drop them."""
    return [r for r in rules
            if r["rule"] not in EDITABLE or r["field"] not in FIELDS[tool_name]]


async def store(request: Request, tool_name: str, rules: list[dict], admin: str, event: str):
    sessions = request.app.state.sessions
    async with sessions() as db:
        row = await db.get(Policy, (tenant.org(), tool_name))
        before = row.rules if row else []
        rules = rules + not_editable(tool_name, before)
        if row:
            row.rules = rules
        else:
            db.add(Policy(tool_name=tool_name, rules=rules))
        db.add(PolicyVersion(tool_name=tool_name, rules=rules, changed_by=admin))
        await db.commit()
    await audit.append(sessions, request_id=tool_name, thread_id="policies",
                       event_type=event, actor_id=admin, before_state=before, after_state=rules)
    return {"tool_name": tool_name, "rules": rules}


@router.put("/{tool_name}")
async def update_policy(tool_name: str, body: Rules, request: Request,
                        admin: str = Depends(require("ADMIN"))):
    check_rules(tool_name, body.rules)
    rules = [r.model_dump(exclude_defaults=True) for r in body.rules]
    return await store(request, tool_name, rules, admin, "POLICY_UPDATED")


class Restore(BaseModel):
    version: int


@router.post("/{tool_name}/restore")
async def restore_policy(tool_name: str, body: Restore, request: Request,
                         admin: str = Depends(require("ADMIN"))):
    """Put an earlier version back in force, as a new version."""
    if tool_name not in FIELDS:
        raise HTTPException(404, "Unknown tool")
    async with request.app.state.sessions() as db:
        old = await db.scalar(select(PolicyVersion).where(
            PolicyVersion.id == body.version, PolicyVersion.tool_name == tool_name))
    if not old:
        raise HTTPException(404, "No such version")
    rules = [r for r in old.rules
             if r["rule"] in EDITABLE and r["field"] in FIELDS[tool_name]]
    return await store(request, tool_name, rules, admin, "POLICY_RESTORED")


class Draft(BaseModel):
    value: float = Field(ge=0, le=1_000_000_000, allow_inf_nan=False)
    proposed: float | None = Field(default=None, ge=0, le=1_000_000_000, allow_inf_nan=False)
    rules: list[Rule] | None = Field(default=None, max_length=20)  # None: the rules in force


@router.post("/{tool_name}/simulate")
async def simulate(tool_name: str, body: Draft, request: Request,
                   admin: str = Depends(require("ADMIN"))):
    """What the rules would say about a value. Reads only: nothing is created or run."""
    if tool_name not in FIELDS:
        raise HTTPException(404, "Unknown tool")
    if body.rules is None:
        rules = (await load(request.app.state.sessions)).get(tool_name, [])
    else:
        check_rules(tool_name, body.rules)
        rules = [r.model_dump(exclude_defaults=True) for r in body.rules]
    field = FIELDS[tool_name][0]
    proposed = body.value if body.proposed is None else body.proposed
    matched, approver, blocked = [], "APPROVER", False
    for rule in rules:
        if rule.get("enabled") is False or rule["field"] != field or rule["rule"] not in EDITABLE:
            continue
        name, limit = rule["rule"], rule["value"]
        if name in guardrails.ROLE_RULES:
            if body.value > limit:
                matched.append(rule)
                if name == "admin_above":
                    approver = "ADMIN"
                elif approver == "APPROVER":
                    approver = "FINANCE_APPROVER"
        elif not guardrails.RULES[name][0]({field: body.value}[field], proposed, limit):
            matched.append(rule)
            blocked = True
    return {"outcome": "BLOCKED" if blocked else "ALLOWED",
            "approver": None if blocked else approver, "matched": matched}
