import os
import uuid

import pytest
from sqlalchemy import create_engine, text

from app import tenant


@pytest.fixture(autouse=True)
def repeats(monkeypatch):
    """Older tests reuse one order number. test_execution turns the rule back on."""
    monkeypatch.setenv("ALLOW_REPEAT_ACTIONS", "true")


def in_first_organization(work):
    """For test helpers that open the database themselves, outside any signed-in request."""
    async def scoped(*args, **kwargs):
        with tenant.use(tenant.DEFAULT):
            return await work(*args, **kwargs)
    return scoped


def fresh_database():
    """A new, empty PostgreSQL database next to TEST_DATABASE_URL, removed afterwards."""
    base = os.environ["TEST_DATABASE_URL"]
    name = f"t_{uuid.uuid4().hex[:16]}"
    admin = create_engine(base, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f"CREATE DATABASE {name}"))
    try:
        yield f"{base.rsplit('/', 1)[0]}/{name}"
    finally:
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
        admin.dispose()


@pytest.fixture
def postgres_url():
    yield from fresh_database()


@pytest.fixture(autouse=True)
def on_postgres(monkeypatch):
    """TEST_ALL_ON_POSTGRES=true runs every test on PostgreSQL, one database each."""
    if os.getenv("TEST_ALL_ON_POSTGRES") != "true":
        yield
        return
    for url in fresh_database():
        monkeypatch.setenv("DATABASE_URL", url)
        yield


sqlite_only = pytest.mark.skipif(os.getenv("TEST_ALL_ON_POSTGRES") == "true",
                                 reason="edits the SQLite file by hand")
