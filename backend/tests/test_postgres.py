"""Races that only a real database can show. Runs when TEST_DATABASE_URL is set."""
import asyncio
import os
import shutil
import subprocess
import uuid
from contextlib import nullcontext

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app import audit
from app.main import create_app
from test_api import ADMIN, APPROVER, decide, start

URL = os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL is not set")


def reset(url):
    """An empty database, as after losing the server."""
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    engine.dispose()


def test_two_api_copies_cannot_refund_one_order_twice(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setenv("ALLOW_REPEAT_ACTIONS", "false")
    order = f"PG-{uuid.uuid4().hex[:10]}"
    # Separate servers do not share a Python lock, so only the database may protect us here.
    monkeypatch.setattr(audit, "_lock", nullcontext())

    async def scenario():
        apps = [create_app(str(tmp_path)), create_app(str(tmp_path))]
        async with apps[0].router.lifespan_context(apps[0]):
            async with apps[1].router.lifespan_context(apps[1]):
                one, two = [httpx.AsyncClient(transport=httpx.ASGITransport(app=a),
                                              base_url="http://t") for a in apps]
                ids = []
                for _ in range(6):
                    r = await one.post("/api/v1/workflows/warranty_refund_v1/runs", headers=APPROVER,
                                       json={"order_id": order, "proposed_amount": 400})
                    ids.append(r.json()["request_id"])
                replies = await asyncio.gather(*(
                    (one if n % 2 else two).post(
                        f"/api/v1/requests/{rid}/decide",
                        headers={**APPROVER, "Idempotency-Key": str(uuid.uuid4())},
                        json={"action": "APPROVE", "version": 1})
                    for n, rid in enumerate(ids)))
                assert sorted(r.status_code for r in replies) == [200, 409, 409, 409, 409, 409]
                check = await two.get("/api/v1/audit-logs/verify", headers=ADMIN)
                assert check.json()["valid"]

    asyncio.run(scenario())


def matching_tools(url) -> list[str]:
    """pg_dump and pg_restore of the server's own major version. A newer pg_restore
    sends settings an older server rejects."""
    engine = create_engine(url)
    with engine.connect() as conn:
        major = int(conn.execute(text("SHOW server_version_num")).scalar()) // 10000
    engine.dispose()
    found = []
    for name in ("pg_dump", "pg_restore"):
        own = f"/usr/lib/postgresql/{major}/bin/{name}"
        tool = own if os.path.exists(own) else shutil.which(name)
        version = subprocess.run([tool, "--version"], capture_output=True, text=True).stdout if tool else ""
        if f") {major}." not in version:
            # On GitHub a missing tool is a failure, so the restore test cannot silently stop running.
            (pytest.fail if os.getenv("CI") else pytest.skip)(f"{name} {major} is not installed")
        found.append(tool)
    return found


def test_a_backup_restores_everything(tmp_path, monkeypatch):
    """The same pg_dump and pg_restore steps as tools/backup.ps1 and tools/restore.ps1."""
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setattr(audit, "_lock", nullcontext())
    pg_dump, pg_restore = matching_tools(URL)
    reset(URL)
    with TestClient(create_app(str(tmp_path))) as c:
        rid = start(c)
        assert decide(c, rid, "APPROVE").status_code == 200
        before = c.get("/api/v1/audit-logs", headers=ADMIN).json()

    plain = URL.replace("postgresql+psycopg://", "postgresql://")
    dump = str(tmp_path / "langgate.dump")
    subprocess.run([pg_dump, "-Fc", "-f", dump, plain], check=True)
    reset(URL)  # the data is gone
    subprocess.run([pg_restore, "-d", plain, "--clean", "--if-exists", "--single-transaction", dump],
                   check=True)

    with TestClient(create_app(str(tmp_path))) as c:
        assert c.get(f"/api/v1/requests/{rid}", headers=ADMIN).json()["status"] == "APPROVED"
        assert c.get("/api/v1/audit-logs", headers=ADMIN).json() == before
        assert c.get("/api/v1/audit-logs/verify", headers=ADMIN).json()["valid"]
