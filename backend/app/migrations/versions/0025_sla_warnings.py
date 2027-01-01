"""Which time limit warnings were already announced, kept apart by organization."""
import sqlalchemy as sa
from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None

TABLES = ("sla_warnings",)


def upgrade():
    op.create_table(
        "sla_warnings",
        sa.Column("org_id", sa.String(32), primary_key=True, server_default="default"),
        sa.Column("request_id", sa.String(36), primary_key=True),
        sa.Column("threshold", sa.String(16), primary_key=True),
        sa.Column("expires_at", sa.Float(), nullable=False))
    op.create_index("ix_sla_warnings_expires_at", "sla_warnings", ["expires_at"])
    if op.get_bind().dialect.name != "postgresql":
        return
    same = "current_setting('app.org', true) IN ('*', org_id)"
    op.execute("ALTER TABLE sla_warnings ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE sla_warnings FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY one_organization ON sla_warnings USING ({same}) WITH CHECK ({same})")


def downgrade():
    op.drop_table("sla_warnings")
