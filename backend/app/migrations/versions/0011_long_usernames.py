"""Allow email addresses as usernames, for single sign-on"""
import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def resize(username: int, request_id: int):
    with op.batch_alter_table("users") as table:
        table.alter_column("username", type_=sa.String(username), existing_nullable=False)
    with op.batch_alter_table("audit_logs") as table:
        table.alter_column("request_id", type_=sa.String(request_id), existing_nullable=False)


def upgrade():
    resize(128, 128)


def downgrade():
    resize(32, 36)
