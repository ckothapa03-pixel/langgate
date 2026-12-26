"""Policy history, rotating sign-in tokens and stored alerts"""
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade():
    versions = op.create_table(
        "policy_versions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tool_name", sa.String(64), nullable=False),
        sa.Column("rules", sa.JSON(), nullable=False),
        sa.Column("changed_by", sa.String(128), nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False))
    op.create_index("ix_policy_versions_tool_name", "policy_versions", ["tool_name"])
    op.create_table(
        "session_tokens",
        sa.Column("sid", sa.String(32), primary_key=True),
        sa.Column("current", sa.String(32), nullable=False),
        sa.Column("previous", sa.String(32), nullable=False),
        sa.Column("rotated_at", sa.Float(), nullable=False),
        sa.Column("expires_at", sa.Float(), nullable=False))
    op.create_table(
        "notifications",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("channel", sa.String(16), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("next_try", sa.Float(), nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False))
    op.create_index("ix_notifications_next_try", "notifications", ["next_try"])
    op.add_column("hitl_requests", sa.Column("policy_version", sa.Integer(), nullable=True))

    # The rules in force today become the first version.
    policies = sa.table("policies", sa.column("tool_name", sa.String), sa.column("rules", sa.JSON))
    now = datetime.now(timezone.utc).isoformat()
    rows = [{"tool_name": r.tool_name, "rules": r.rules, "changed_by": "SYSTEM", "created_at": now}
            for r in op.get_bind().execute(sa.select(policies))]
    if rows:
        op.bulk_insert(versions, rows)


def downgrade():
    op.drop_column("hitl_requests", "policy_version")
    for table in ("notifications", "session_tokens", "policy_versions"):
        op.drop_table(table)
