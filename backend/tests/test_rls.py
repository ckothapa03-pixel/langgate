"""The database refuses another organization's rows, even to SQL with no filter in it."""
import asyncio
import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app import tenant
from app.db import Base
from app.main import create_app
from app.tenant import Tenant
from test_api import client, decide, start  # noqa: F401
from test_tenants import mail, sign_up  # noqa: F401

postgres = pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="PostgreSQL only")


def test_every_tenant_table_has_a_policy():
    import importlib

    covered = {table for name in ("0022_row_level_security", "0025_sla_warnings")
               for table in importlib.import_module(f"app.migrations.versions.{name}").TABLES}
    tenant_tables = {m.local_table.name for m in Base.registry.mappers
                     if issubclass(m.class_, Tenant)}
    assert tenant_tables == covered


def test_two_organizations_may_use_the_same_request_key(client, mail):  # noqa: F811
    rid = start(client)
    decide(client, rid, "APPROVE", key="same-key")
    other = sign_up(client, mail, "owner@acme.test", "Acme")
    sent = client.post("/api/v1/agents", headers=other, json={"name": "bot"}).json()["key"]
    action = {"external_id": "1", "tool_name": "cancel_order", "args": {"order_id": "A"},
              "summary": "Cancel order A"}
    made = client.post("/api/v1/agent/actions", headers={"Authorization": f"Bearer {sent}"}, json=action)
    assert made.status_code in (200, 201), made.text
    r = decide(client, made.json()["request_id"], "APPROVE", key="same-key", headers=other)
    assert r.status_code == 200, r.text


@pytest.fixture
def postgres_client(postgres_url, monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", postgres_url)
    with TestClient(create_app(str(tmp_path))) as c:
        yield c


@postgres
def test_raw_sql_sees_only_the_current_organization(postgres_client, mail):  # noqa: F811
    client = postgres_client
    start(client)
    sign_up(client, mail, "owner@acme.test", "Acme")
    sessions = client.app.state.sessions

    async def orgs(value, sql="SELECT DISTINCT org_id FROM users"):
        tenant.current.set(value)
        async with sessions() as db:
            return {row[0] for row in (await db.execute(text(sql))).all()}

    everything = client.portal.call(orgs, "*")
    assert len(everything) == 2 and "default" in everything
    assert client.portal.call(orgs, "default") == {"default"}
    assert client.portal.call(orgs, None) == set()  # nobody named, nothing shown
    acme = next(iter(everything - {"default"}))
    assert client.portal.call(orgs, acme, "SELECT DISTINCT org_id FROM hitl_requests") == set()

    async def steal():
        tenant.current.set(acme)
        async with sessions() as db:
            moved = await db.execute(text("UPDATE users SET role = 'ADMIN' WHERE org_id = 'default'"))
            assert moved.rowcount == 0  # not visible, so not changeable
            await db.execute(text(
                "INSERT INTO policies (org_id, tool_name, rules) VALUES ('default', 'x', '[]')"))

    with pytest.raises(DBAPIError, match="row-level security"):
        client.portal.call(steal)
