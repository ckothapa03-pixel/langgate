"""Permanent single sign-on identity, a lowest risk level per agent, room for encrypted keys"""
import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("sso_subject", sa.String(255), nullable=True))
    op.add_column("agent_keys", sa.Column("min_risk", sa.String(16), nullable=False,
                                          server_default="HIGH"))
    with op.batch_alter_table("users") as batch:
        batch.alter_column("totp_secret", type_=sa.String(255), existing_type=sa.String(64),
                           existing_nullable=True)


def downgrade():
    with op.batch_alter_table("users") as batch:
        batch.alter_column("totp_secret", type_=sa.String(64), existing_type=sa.String(255),
                           existing_nullable=True)
    op.drop_column("agent_keys", "min_risk")
    op.drop_column("users", "sso_subject")
