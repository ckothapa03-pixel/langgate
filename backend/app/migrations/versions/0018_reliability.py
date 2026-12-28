"""Attempt history, approved kept apart from done, repeatable agent reports, emergency stop"""
import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("hitl_requests", sa.Column("execution_status", sa.String(24), nullable=False,
                                             server_default="NOT_RUN"))
    op.add_column("agent_actions", sa.Column("succeeded", sa.Boolean(), nullable=True))
    op.add_column("agent_actions", sa.Column("reference", sa.String(128), nullable=True))
    op.create_table(
        "execution_attempts",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("request_id", sa.String(36),
                  sa.ForeignKey("hitl_requests.id", name="fk_execution_attempts_request"),
                  nullable=False),
        sa.Column("started_at", sa.String(40), nullable=False),
        sa.Column("finished_at", sa.String(40), nullable=True),
        sa.Column("outcome", sa.String(24), nullable=True),
        sa.Column("note", sa.Text(), nullable=False))
    op.create_index("ix_execution_attempts_request_id", "execution_attempts", ["request_id"])
    op.create_table(
        "system_flags",
        sa.Column("name", sa.String(64), primary_key=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("changed_by", sa.String(128), nullable=False),
        sa.Column("changed_at", sa.String(40), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False))

    # Fill in existing requests from what is already known. Later lines refine earlier ones.
    for statement in (
        "UPDATE hitl_requests SET execution_status = 'DONE' WHERE status IN ('APPROVED','EDITED')",
        "UPDATE hitl_requests SET execution_status = 'FAILED' WHERE status = 'FAILED'",
        "UPDATE hitl_requests SET execution_status = 'UNKNOWN' WHERE status = 'UNKNOWN'",
        "UPDATE hitl_requests SET execution_status = 'WAITING_FOR_AGENT' "
        "WHERE workflow_name = 'external_action_v1' AND status IN ('APPROVED','EDITED')",
        "UPDATE hitl_requests SET execution_status = 'DONE' WHERE id IN "
        "(SELECT request_id FROM audit_logs WHERE event_type = 'AGENT_EXECUTED')",
        "UPDATE hitl_requests SET execution_status = 'FAILED' WHERE id IN "
        "(SELECT request_id FROM audit_logs WHERE event_type = 'AGENT_FAILED')",
    ):
        op.execute(statement)


def downgrade():
    op.drop_table("system_flags")
    op.drop_index("ix_execution_attempts_request_id", "execution_attempts")
    op.drop_table("execution_attempts")
    op.drop_column("agent_actions", "reference")
    op.drop_column("agent_actions", "succeeded")
    op.drop_column("hitl_requests", "execution_status")
