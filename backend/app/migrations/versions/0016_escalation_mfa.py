"""Escalation of waiting requests, and two-step login"""
import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("hitl_requests", sa.Column("escalated_at", sa.String(40), nullable=True))
    op.add_column("users", sa.Column("totp_secret", sa.String(64), nullable=True))
    op.add_column("users", sa.Column("totp_on", sa.Boolean(), nullable=False,
                                     server_default=sa.false()))
    op.add_column("users", sa.Column("totp_last_step", sa.Integer(), nullable=True))
    op.add_column("users", sa.Column("recovery_codes", sa.Text(), nullable=True))


def downgrade():
    for column in ("recovery_codes", "totp_last_step", "totp_on", "totp_secret"):
        op.drop_column("users", column)
    op.drop_column("hitl_requests", "escalated_at")
