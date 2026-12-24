"""Record when each request was decided"""
import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("hitl_requests", sa.Column("decided_at", sa.String(40)))
    # Fill in older requests from the audit log.
    op.execute("""
        UPDATE hitl_requests SET decided_at = (
            SELECT max(created_at) FROM audit_logs
            WHERE audit_logs.request_id = hitl_requests.id
              AND event_type IN ('APPROVED', 'EDITED', 'REJECTED', 'EXPIRED'))
    """)


def downgrade():
    with op.batch_alter_table("hitl_requests") as table:
        table.drop_column("decided_at")
