"""The database itself keeps organizations apart, and request keys are unique per organization."""
import sqlalchemy as sa
from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None

# Every table whose rows belong to one organization. A test compares this with the models.
TABLES = ("hitl_requests", "claims", "execution_jobs", "execution_attempts", "system_flags",
          "order_locks", "policies", "policy_versions", "notifications", "agent_keys",
          "agent_actions", "users", "audit_logs")
NAME = "uq_hitl_requests_org_id_idempotency_key"


def old_name() -> str | None:
    for found in sa.inspect(op.get_bind()).get_unique_constraints("hitl_requests"):
        if found["column_names"] == ["idempotency_key"]:
            return found["name"] or "uq_hitl_requests_idempotency_key"
    return None


def upgrade():
    # One organization's request key must never collide with, or reveal, another's.
    convention = {"uq": "uq_%(table_name)s_%(column_0_name)s"}  # names SQLite's unnamed one
    existing = old_name()
    with op.batch_alter_table("hitl_requests", naming_convention=convention) as batch:
        if existing:
            batch.drop_constraint(existing, type_="unique")
        batch.create_unique_constraint(NAME, ["org_id", "idempotency_key"])
    if op.get_bind().dialect.name != "postgresql":
        return
    same = "current_setting('app.org', true) IN ('*', org_id)"
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")  # the owner obeys it too
        op.execute(f"CREATE POLICY one_organization ON {table} USING ({same}) WITH CHECK ({same})")


def downgrade():
    if op.get_bind().dialect.name == "postgresql":
        for table in TABLES:
            op.execute(f"DROP POLICY one_organization ON {table}")
            op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
            op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    with op.batch_alter_table("hitl_requests") as batch:
        batch.drop_constraint(NAME, type_="unique")
        batch.create_unique_constraint("hitl_requests_idempotency_key_key", ["idempotency_key"])
