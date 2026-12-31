"""Who and what each sign-in is, and a per-agent emergency stop."""
import sqlalchemy as sa
from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None

SESSION = (("username", sa.String(128)), ("version", sa.Integer()), ("device", sa.String(256)),
           ("ip", sa.String(45)), ("created_at", sa.Float()))


def upgrade():
    for name, kind in SESSION:
        op.add_column("session_tokens", sa.Column(name, kind, nullable=True))
    op.create_index("ix_session_tokens_username", "session_tokens", ["username"])
    op.add_column("agent_keys",
                  sa.Column("stopped", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    op.drop_column("agent_keys", "stopped")
    op.drop_index("ix_session_tokens_username", "session_tokens")
    with op.batch_alter_table("session_tokens") as batch:
        for name, _ in SESSION:
            batch.drop_column(name)
