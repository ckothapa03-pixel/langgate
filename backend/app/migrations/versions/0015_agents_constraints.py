"""Agent keys, and the database now enforces valid states and references"""
import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

CHILDREN = {"claims": "fk_claims_request", "execution_jobs": "fk_execution_jobs_request",
            "order_locks": "fk_order_locks_request"}


def upgrade():
    op.create_table(
        "agent_keys",
        sa.Column("name", sa.String(32), primary_key=True),
        sa.Column("key_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.String(128), nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False))
    op.create_table(
        "agent_actions",
        sa.Column("agent", sa.String(32), primary_key=True),
        sa.Column("external_id", sa.String(128), primary_key=True),
        sa.Column("thread_id", sa.String(128), nullable=False),
        sa.Column("reported", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False))
    for table, name in CHILDREN.items():
        # Rows that point at nothing would stop the constraint from being added.
        op.execute(f"DELETE FROM {table} WHERE request_id NOT IN (SELECT id FROM hitl_requests)")  # nosec B608
        with op.batch_alter_table(table) as batch:
            batch.create_foreign_key(name, "hitl_requests", ["request_id"], ["id"])
    with op.batch_alter_table("hitl_requests") as batch:
        batch.create_check_constraint(
            "ck_hitl_requests_status",
            "status IN ('PENDING','RESUMING','APPROVED','EDITED','REJECTED',"
            "'EXPIRED','FAILED','UNKNOWN')")
        batch.create_check_constraint(
            "ck_hitl_requests_risk", "risk_level IN ('LOW','MEDIUM','HIGH','CRITICAL')")


def downgrade():
    with op.batch_alter_table("hitl_requests") as batch:
        batch.drop_constraint("ck_hitl_requests_risk")
        batch.drop_constraint("ck_hitl_requests_status")
    for table, name in CHILDREN.items():
        with op.batch_alter_table(table) as batch:
            batch.drop_constraint(name)
    op.drop_table("agent_actions")
    op.drop_table("agent_keys")
