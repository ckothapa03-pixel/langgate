"""Baseline: the tables that existed before migrations were added"""
import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    # Databases made by earlier versions already have some of these, so keep what is there.
    existing = set(sa.inspect(op.get_bind()).get_table_names())

    if "hitl_requests" not in existing:
        op.create_table(
            "hitl_requests",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("thread_id", sa.String(128), nullable=False),
            sa.Column("checkpoint_id", sa.String(128), nullable=False),
            sa.Column("workflow_name", sa.String(128), nullable=False),
            sa.Column("node_name", sa.String(128), nullable=False),
            sa.Column("tool_name", sa.String(128), nullable=False),
            sa.Column("risk_level", sa.String(16), nullable=False),
            sa.Column("status", sa.String(24), nullable=False),
            sa.Column("summary", sa.Text, nullable=False),
            sa.Column("proposed_args", sa.JSON, nullable=False),
            sa.Column("final_args", sa.JSON),
            sa.Column("args_json_schema", sa.JSON, nullable=False),
            sa.Column("editable_fields", sa.JSON, nullable=False),
            sa.Column("context_snapshot", sa.JSON, nullable=False),
            sa.Column("decided_by", sa.String(128)),
            sa.Column("decision_reason", sa.Text),
            sa.Column("version", sa.Integer, nullable=False),
            sa.Column("idempotency_key", sa.String(128), unique=True),
            sa.Column("created_at", sa.String(40), nullable=False))
        for column in ("thread_id", "risk_level", "status"):
            op.create_index(f"ix_hitl_requests_{column}", "hitl_requests", [column])

    if "claims" not in existing:
        op.create_table(
            "claims",
            sa.Column("request_id", sa.String(36), primary_key=True),
            sa.Column("claimed_by", sa.String(128), nullable=False),
            sa.Column("expires_at", sa.Float, nullable=False))

    if "audit_logs" not in existing:
        op.create_table(
            "audit_logs",
            sa.Column("seq_id", sa.Integer, primary_key=True, autoincrement=True),
            sa.Column("request_id", sa.String(36), nullable=False),
            sa.Column("thread_id", sa.String(128), nullable=False),
            sa.Column("event_type", sa.String(32), nullable=False),
            sa.Column("actor_id", sa.String(128), nullable=False),
            sa.Column("before_state", sa.JSON),
            sa.Column("after_state", sa.JSON),
            sa.Column("reason", sa.Text),
            sa.Column("prev_hash", sa.String(64), nullable=False, unique=True),
            sa.Column("record_hash", sa.String(64), nullable=False),
            sa.Column("created_at", sa.String(40), nullable=False))


def downgrade():
    for table in ("audit_logs", "claims", "hitl_requests"):
        op.drop_table(table)
