"""Keeps each organization's data apart, in one place.

Every query made through a database session is limited to the current organization. With no
organization set, a query on tenant data fails instead of returning everyone's rows, so a
forgotten filter cannot leak. Background jobs use `system()` to look across organizations, and
must switch to a row's own organization with `use()` before writing anything.
"""
from contextlib import contextmanager
from contextvars import ContextVar

from sqlalchemy import String, event
from sqlalchemy.orm import Mapped, Session, mapped_column, with_loader_criteria

DEFAULT = "default"  # the organization that existed before there were organizations
SYSTEM = "*"
current: ContextVar[str | None] = ContextVar("organization", default=None)


def org() -> str:
    """The organization new rows belong to."""
    value = current.get()
    if value is None or value == SYSTEM:
        raise RuntimeError("No organization is set for this write")
    return value


@contextmanager
def use(value: str):
    token = current.set(value)
    try:
        yield
    finally:
        current.reset(token)


def system():
    return use(SYSTEM)


def is_default() -> bool:
    return current.get() == DEFAULT


class Tenant:
    """Marks a table whose rows belong to one organization."""

    org_id: Mapped[str] = mapped_column(String(32), default=org, server_default=DEFAULT, index=True)


@event.listens_for(Session, "do_orm_execute")
def _limit_to_organization(state):
    if state.is_column_load or state.is_relationship_load:
        return
    if not (state.is_select or state.is_update or state.is_delete):
        return
    value = current.get()
    if value == SYSTEM:
        return
    if value is None:
        if any(issubclass(m.class_, Tenant) for m in state.all_mappers):
            raise RuntimeError("A query on tenant data needs an organization")
        return
    state.statement = state.statement.options(
        with_loader_criteria(Tenant, lambda cls: cls.org_id == value, include_aliases=True))
