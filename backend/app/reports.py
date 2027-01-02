"""Numbers about the approval queue, for the Reports screen."""
import statistics
from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select

from . import sla
from .auth import require
from .db import HITLRequest

router = APIRouter(prefix="/api/v1/reports", tags=["Reports"])
APPROVED = ("APPROVED", "EDITED")


def minutes(row) -> float:
    taken = datetime.fromisoformat(row.decided_at) - datetime.fromisoformat(row.created_at)
    return taken.total_seconds() / 60


def outcomes(rows: list) -> dict:
    """What happened to approved actions, by the evidence for it."""
    done = Counter(row.outcome_source for row in rows if row.execution_status == "DONE")
    by_status = Counter(row.execution_status for row in rows)
    return {"confirmed_by_service": done["service"], "reported_by_agent": done["agent"],
            "confirmed_by_admin": done["admin"], "source_not_recorded": done[None],
            "simulated": by_status["SIMULATED"], "failed": by_status["FAILED"],
            "waiting_for_agent": by_status["WAITING_FOR_AGENT"]}


def summarise(rows: list, waiting: list, unconfirmed: list = ()) -> dict:
    """rows: requests created in the period. waiting: every request still pending.
    unconfirmed: every request whose outcome a person still has to settle."""
    by_status = Counter(row.status for row in rows)
    # Expiries are decided by the system, so they say nothing about how fast people are.
    decided = [r for r in rows if r.decided_at and r.decided_by not in (None, "SYSTEM")]
    approved = sum(by_status[s] for s in APPROVED)
    answered = approved + by_status["REJECTED"]
    value = sum((Decimal(str((r.final_args or {}).get("refund_amount") or 0))
                 for r in rows
                 # Only our own refunds: an outside agent may use the same field name.
                 if r.status in APPROVED and r.tool_name == "issue_refund"), Decimal(0))
    reviewers: dict[str, list] = {}
    for row in decided:
        reviewers.setdefault(row.decided_by, []).append(row)
    days = Counter(row.created_at[:10] for row in rows)
    return {
        "created": len(rows),
        "waiting_now": len(waiting),
        "escalated_now": sum(1 for r in waiting if r.escalated_at),
        "due_soon_now": sum(1 for r in waiting if sla.due_soon(r)),
        "by_status": dict(by_status),
        "outcomes": outcomes(rows),
        "unknown_now": sum(1 for r in unconfirmed if r.execution_status != "DEAD_LETTER"),
        "exhausted_now": sum(1 for r in unconfirmed if r.execution_status == "DEAD_LETTER"),
        # Approved is not the same as done: simulated actions are not counted here.
        "executed": sum(1 for r in rows if r.execution_status == "DONE"),
        "failed": sum(1 for r in rows if r.execution_status == "FAILED"),
        "median_decision_minutes":
            round(statistics.median(map(minutes, decided)), 1) if decided else None,
        "rejected_percent": round(100 * by_status["REJECTED"] / answered, 1) if answered else None,
        "approved_refunds": f"{value:.2f}",
        "reviewers": [{"username": name, "decisions": len(mine),
                       "median_minutes": round(statistics.median(map(minutes, mine)), 1)}
                      for name, mine in sorted(reviewers.items(), key=lambda i: -len(i[1]))],
        "per_day": [{"day": day, "created": days[day]} for day in sorted(days)],
    }


@router.get("")
async def report(request: Request, days: int = Query(30, ge=1, le=366),
                 user: str = Depends(require("APPROVER", "ADMIN", "AUDITOR"))):
    # Whole days (UTC), so the numbers match the list's created_from filter.
    since = (datetime.now(timezone.utc).date() - timedelta(days=days - 1)).isoformat()
    async with request.app.state.sessions() as db:
        rows = (await db.scalars(
            select(HITLRequest).where(HITLRequest.created_at >= since))).all()
        waiting = (await db.scalars(
            select(HITLRequest).where(HITLRequest.status == "PENDING"))).all()
        unconfirmed = (await db.scalars(
            select(HITLRequest).where(HITLRequest.status == "UNKNOWN"))).all()
    return {"days": days, "since": since, **summarise(rows, waiting, unconfirmed)}
