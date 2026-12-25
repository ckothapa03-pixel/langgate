"""Store guardrail policies in the database"""
import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "policies",
        sa.Column("tool_name", sa.String(64), primary_key=True),
        sa.Column("rules", sa.JSON, nullable=False))


def downgrade():
    op.drop_table("policies")
