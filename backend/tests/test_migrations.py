import sqlite3

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.operations import Operations
from conftest import sqlite_only
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app import migrate
from app.db import Base
from app.main import create_app
from test_api import APPROVER, decide, start


def test_migrations_match_the_models():
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        migrate.upgrade(conn)
        assert compare_metadata(MigrationContext.configure(conn, opts={
            "include_object": lambda obj, name, kind, reflected, other: name != "alembic_version"
        }), Base.metadata) == []


@sqlite_only
def test_old_database_is_upgraded_without_losing_data(tmp_path):
    with TestClient(create_app(str(tmp_path))) as c:
        rid = start(c)
        decide(c, rid, "APPROVE")
    # Turn it back into a database from before migrations existed.
    db = sqlite3.connect(tmp_path / "langgate.db")
    db.execute("ALTER TABLE hitl_requests DROP COLUMN decided_at")
    db.execute("DROP INDEX ix_hitl_requests_status_created")
    db.execute("DROP TABLE revoked_sessions")
    db.execute("DROP TABLE users")
    db.execute("DROP TABLE policies")
    db.execute("ALTER TABLE hitl_requests DROP COLUMN assigned_role")
    db.execute("ALTER TABLE audit_logs DROP COLUMN user_agent")
    db.execute("ALTER TABLE audit_logs DROP COLUMN actor_role")
    db.execute("ALTER TABLE hitl_requests DROP COLUMN created_by")
    db.execute("ALTER TABLE audit_logs DROP COLUMN ip_address")
    db.execute("DROP TABLE sla_warnings")
    db.execute("DROP TABLE execution_jobs")
    db.execute("DROP TABLE order_locks")
    for table in ("policy_versions", "session_tokens", "notifications", "agent_keys", "agent_actions"):
        db.execute(f"DROP TABLE {table}")
    db.execute("ALTER TABLE hitl_requests DROP COLUMN policy_version")
    db.execute("ALTER TABLE hitl_requests DROP COLUMN escalated_at")
    db.execute("ALTER TABLE hitl_requests DROP COLUMN execution_status")
    db.execute("DROP TABLE execution_attempts")
    db.execute("DROP TABLE system_flags")
    db.execute("DROP TABLE organizations")
    db.execute("DROP TABLE invites")
    db.commit()
    with create_engine(f"sqlite:///{tmp_path / 'langgate.db'}").begin() as conn:
        with Operations(MigrationContext.configure(conn)).batch_alter_table("hitl_requests") as batch:
            batch.drop_constraint("uq_hitl_requests_org_id_idempotency_key", type_="unique")
    for table in ("hitl_requests", "claims", "audit_logs"):
        db.execute(f"DROP INDEX ix_{table}_org_id")
        db.execute(f"ALTER TABLE {table} DROP COLUMN org_id")
    db.execute("DROP TABLE alembic_version")
    db.commit()
    db.close()

    with TestClient(create_app(str(tmp_path))) as c:
        row = c.get(f"/api/v1/requests/{rid}", headers=APPROVER).json()
        assert row["status"] == "APPROVED" and row["decided_at"]
    db = sqlite3.connect(tmp_path / "langgate.db")  # the old refund still counts
    assert db.execute("SELECT order_id, request_id FROM order_locks").fetchall() == [("CSO-98421", rid)]
    db.close()
