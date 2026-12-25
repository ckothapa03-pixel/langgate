"""Show which role a request needs"""
import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("hitl_requests", sa.Column("assigned_role", sa.String(32)))


def downgrade():
    op.drop_column("hitl_requests", "assigned_role")
