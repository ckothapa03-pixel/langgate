"""Queue and audit filters."""
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import and_, or_

from . import sla
from .db import HITLRequest


def between(column, start: date | None, end: date | None) -> list:
    """Whole days, in UTC. Timestamps are ISO text, which sorts in time order."""
    clauses = []
    if start:
        clauses.append(column >= start.isoformat())
    if end:
        clauses.append(column < (end + timedelta(days=1)).isoformat())
    return clauses


def queue(state: str):
    """Which queue a request is in. "decided" is kept for existing clients: closed plus unknown."""
    unfinished = HITLRequest.status.in_(("PENDING", "RESUMING"))
    if state == "open":
        return unfinished
    if state == "investigate":
        return HITLRequest.status == "UNKNOWN"
    if state == "closed":
        return and_(~unfinished, HITLRequest.status != "UNKNOWN")
    return ~unfinished


def by_time_limit(state: str, now: datetime | None = None):
    """Pending requests that are past their limit, or due soon as sla.due_soon defines it."""
    now = now or datetime.now(timezone.utc)
    options = []
    for level in sla.DEFAULT_SECONDS:
        if state == "breached":
            limit = timedelta(seconds=sla.seconds_for(level))
            options.append(and_(HITLRequest.risk_level == level,
                                HITLRequest.created_at <= (now - limit).isoformat()))
        else:
            after, until = sla.due_soon_created(level, now)
            options.append(and_(HITLRequest.risk_level == level,
                                HITLRequest.created_at > after.isoformat(),
                                HITLRequest.created_at <= until.isoformat()))
    return and_(HITLRequest.status == "PENDING", or_(*options))
