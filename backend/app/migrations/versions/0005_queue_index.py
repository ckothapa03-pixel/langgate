"""Index for listing the queue by status, newest first"""
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index("ix_hitl_requests_status_created", "hitl_requests", ["status", "created_at"])


def downgrade():
    op.drop_index("ix_hitl_requests_status_created", table_name="hitl_requests")
