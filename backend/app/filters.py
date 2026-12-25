"""Queue and audit filters."""
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import and_, or_

from . import sla
from .db import HITLRequest

DUE_SOON = timedelta(minutes=15)


def between(column, start: date | None, end: date | None) -> list:
    """Whole days, in UTC. Timestamps are ISO text, which sorts in time order."""
    clauses = []
    if start:
        clauses.append(column >= start.isoformat())
    if end:
        clauses.append(column < (end + timedelta(days=1)).isoformat())
    return clauses


def by_time_limit(state: str):
    """Pending requests that are past their limit, or within 15 minutes of it."""
    now = datetime.now(timezone.utc)
    options = []
    for level in sla.DEFAULT_SECONDS:
        limit = timedelta(seconds=sla.seconds_for(level))
        if state == "breached":
            options.append(and_(HITLRequest.risk_level == level,
                                HITLRequest.created_at <= (now - limit).isoformat()))
        else:
            options.append(and_(HITLRequest.risk_level == level,
                                HITLRequest.created_at > (now - limit).isoformat(),
                                HITLRequest.created_at <= (now - limit + DUE_SOON).isoformat()))
    return and_(HITLRequest.status == "PENDING", or_(*options))
