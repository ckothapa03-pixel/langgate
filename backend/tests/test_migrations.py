import sqlite3

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from conftest import sqlite_only
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app import migrate
from app.db import Base
from app.main import create_app
from test_api import ADMIN, APPROVER, decide, start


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
    db.execute("ALTER TABLE hitl_requests DROP COLUMN outcome_source")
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


@sqlite_only
def test_upgrade_finds_who_reported_each_outcome_in_the_audit_log(tmp_path):
    with TestClient(create_app(str(tmp_path))) as c:
        key = c.post("/api/v1/agents", headers=ADMIN, json={"name": "billing"}).json()["key"]
        mine = {"Authorization": f"Bearer {key}"}
        rid = c.post("/api/v1/agent/actions", headers=mine, json={
            "external_id": "m-1", "tool_name": "send_coupon", "summary": "Give a coupon",
            "args": {"amount": 1}}).json()["request_id"]
        assert decide(c, rid, "APPROVE").status_code == 200
        assert c.post("/api/v1/agent/actions/m-1/done", headers=mine,
                      json={"succeeded": True, "reference": "CPN-1"}).status_code == 200
        built_in = start(c)
        decide(c, built_in, "APPROVE")

    # Back to the schema before 0026, which had nowhere to keep this.
    config = Config()
    config.set_main_option("script_location", str(migrate.MIGRATIONS))
    engine = create_engine(f"sqlite:///{tmp_path}/langgate.db")
    with engine.connect() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0025")
        connection.commit()
    engine.dispose()

    with TestClient(create_app(str(tmp_path))) as c:  # upgrades again
        rows = {r: c.get(f"/api/v1/requests/{r}", headers=ADMIN).json() for r in (rid, built_in)}
    assert rows[rid]["outcome_source"] == "agent"
    assert rows[built_in]["outcome_source"] is None  # nothing recorded how it ended, so nothing is claimed


def to_0025(path):
    config = Config()
    config.set_main_option("script_location", str(migrate.MIGRATIONS))
    engine = create_engine(f"sqlite:///{path}/langgate.db")
    with engine.connect() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0025")
        connection.commit()
    engine.dispose()


@sqlite_only
def test_upgrade_never_hands_an_admin_confirmed_action_back_to_the_agent(tmp_path):
    with TestClient(create_app(str(tmp_path))) as c:
        key = c.post("/api/v1/agents", headers=ADMIN, json={"name": "billing"}).json()["key"]
        mine = {"Authorization": f"Bearer {key}"}
        rid = c.post("/api/v1/agent/actions", headers=mine, json={
            "external_id": "m-2", "tool_name": "send_coupon", "summary": "Give a coupon",
            "args": {"amount": 1}}).json()["request_id"]
        assert decide(c, rid, "APPROVE").status_code == 200
    to_0025(tmp_path)
    # What the released code left behind after an admin confirmed it: still "waiting".
    db = sqlite3.connect(tmp_path / "langgate.db")
    db.execute("INSERT INTO audit_logs (org_id, request_id, thread_id, event_type, actor_id, created_at, "
               "prev_hash, record_hash) SELECT org_id, request_id, thread_id, 'CONFIRMED_DONE', 'admin', "
               "created_at, record_hash, 'made-up' FROM audit_logs ORDER BY seq_id DESC LIMIT 1")
    db.commit()
    db.close()

    with TestClient(create_app(str(tmp_path))) as c:
        answer = c.get("/api/v1/agent/actions/m-2", headers=mine).json()
        assert (answer["may_execute"], answer["args"]) == (False, None)
        assert (answer["execution_status"], answer["outcome_source"]) == ("DONE", "admin")


@sqlite_only
def test_upgrade_relabels_old_simulated_and_given_up_attempts(tmp_path):
    with TestClient(create_app(str(tmp_path))) as c:
        rid = start(c)
        decide(c, rid, "APPROVE")
    to_0025(tmp_path)
    db = sqlite3.connect(tmp_path / "langgate.db")
    db.execute("UPDATE execution_attempts SET outcome = 'DONE'")  # how M0.4 first saved it
    db.execute("INSERT INTO execution_attempts (org_id, request_id, started_at, finished_at, outcome, note) "
               "SELECT org_id, request_id, started_at, finished_at, 'UNKNOWN', "
               "'No connection. Gave up after 5 tries.' FROM execution_attempts")
    db.commit()
    db.close()

    with TestClient(create_app(str(tmp_path))) as c:
        tries = c.get(f"/api/v1/requests/{rid}/attempts", headers=ADMIN).json()
    assert [t["outcome"] for t in tries] == ["SIMULATED", "EXHAUSTED"]
