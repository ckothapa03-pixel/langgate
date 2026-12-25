"""Record the caller's IP address in the audit log"""
import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("audit_logs", sa.Column("ip_address", sa.String(45)))


def downgrade():
    op.drop_column("audit_logs", "ip_address")
