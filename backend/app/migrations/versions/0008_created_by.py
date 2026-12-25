"""Remember who created each request"""
import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("hitl_requests", sa.Column("created_by", sa.String(128)))


def downgrade():
    op.drop_column("hitl_requests", "created_by")
