"""Scheduled retries, and limits on agent keys"""
import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("execution_jobs", sa.Column("next_try", sa.Float(), nullable=True))
    op.add_column("execution_jobs", sa.Column("uncertain", sa.Boolean(), nullable=False,
                                              server_default=sa.false()))
    # A job that already started and is still here may have run.
    op.execute(sa.text("UPDATE execution_jobs SET uncertain = :yes WHERE attempts > 0")
               .bindparams(yes=True))
    op.add_column("agent_keys", sa.Column("key_days", sa.Integer(), nullable=True))
    op.add_column("agent_keys", sa.Column("expires_at", sa.Float(), nullable=True))
    op.add_column("agent_keys", sa.Column("tools", sa.JSON(), nullable=True))


def downgrade():
    for column in ("tools", "expires_at", "key_days"):
        op.drop_column("agent_keys", column)
    op.drop_column("execution_jobs", "uncertain")
    op.drop_column("execution_jobs", "next_try")
