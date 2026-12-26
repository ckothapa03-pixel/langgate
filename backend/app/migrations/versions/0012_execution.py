"""Durable execution jobs, and one refund or replacement per order"""
import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "execution_jobs",
        sa.Column("request_id", sa.String(36), primary_key=True),
        sa.Column("decision", sa.String(24), nullable=False),
        sa.Column("final_args", sa.JSON(), nullable=False),
        sa.Column("reviewer", sa.String(128), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("lease_until", sa.Float(), nullable=False))
    locks = op.create_table(
        "order_locks",
        sa.Column("tool_name", sa.String(128), primary_key=True),
        sa.Column("order_id", sa.String(128), primary_key=True),
        sa.Column("request_id", sa.String(36), nullable=False))
    op.create_index("ix_order_locks_request_id", "order_locks", ["request_id"])

    # Orders that were already refunded or replaced count too.
    requests = sa.table("hitl_requests", sa.column("id", sa.String), sa.column("status", sa.String),
                        sa.column("tool_name", sa.String), sa.column("final_args", sa.JSON))
    done = op.get_bind().execute(sa.select(requests).where(
        requests.c.status.in_(("APPROVED", "EDITED")),
        requests.c.tool_name.in_(("issue_refund", "send_replacement"))))
    found = {}
    for row in done:
        order = (row.final_args or {}).get("order_id")
        if order:
            found[(row.tool_name, str(order)[:128])] = row.id
    if found:
        op.bulk_insert(locks, [{"tool_name": t, "order_id": o, "request_id": r}
                               for (t, o), r in found.items()])


def downgrade():
    op.drop_table("order_locks")
    op.drop_table("execution_jobs")
