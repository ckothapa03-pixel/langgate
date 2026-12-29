"""What onboarding asks for: the person's name and the organization's details."""
import sqlalchemy as sa
from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None

ORGANIZATION = (("slug", 50), ("type", 40), ("team_size", 20), ("workspace", 80))


def upgrade():
    op.add_column("users", sa.Column("full_name", sa.String(120), nullable=True))
    for name, length in ORGANIZATION:
        op.add_column("organizations", sa.Column(name, sa.String(length), nullable=True))
    op.execute("UPDATE organizations SET slug = 'default' WHERE id = 'default'")
    op.create_index("ix_organizations_slug", "organizations", ["slug"], unique=True)


def downgrade():
    op.drop_index("ix_organizations_slug", "organizations")
    for name, _ in ORGANIZATION:
        op.drop_column("organizations", name)
    op.drop_column("users", "full_name")
