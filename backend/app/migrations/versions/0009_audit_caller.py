"""Record the caller's browser and role in the audit log"""
import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("audit_logs", sa.Column("user_agent", sa.String(256)))
    op.add_column("audit_logs", sa.Column("actor_role", sa.String(16)))


def downgrade():
    op.drop_column("audit_logs", "actor_role")
    op.drop_column("audit_logs", "user_agent")
