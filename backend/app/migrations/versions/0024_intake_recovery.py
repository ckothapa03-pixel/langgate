"""What an interrupted submission needs to be finished exactly once."""
import sqlalchemy as sa
from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None

NULLABLE = (("fingerprint", sa.String(64)), ("payload", sa.JSON()), ("request_id", sa.String(36)))
COUNTED = (("lease_until", sa.Float()), ("attempts", sa.Integer()))


def upgrade():
    for name, kind in NULLABLE:
        op.add_column("agent_actions", sa.Column(name, kind, nullable=True))
    for name, kind in COUNTED:
        op.add_column("agent_actions", sa.Column(name, kind, nullable=False, server_default="0"))


def downgrade():
    with op.batch_alter_table("agent_actions") as batch:
        for name, _ in NULLABLE + COUNTED:
            batch.drop_column(name)
