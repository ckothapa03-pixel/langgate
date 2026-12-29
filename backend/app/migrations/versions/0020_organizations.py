"""Organizations. Everything that already exists belongs to the "default" one."""
import sqlalchemy as sa
from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None

PLAIN = ("hitl_requests", "claims", "execution_jobs", "execution_attempts", "policy_versions",
         "notifications", "users", "audit_logs")
# table -> the rest of its primary key, which is now unique only inside one organization
KEYED = {"system_flags": ["name"], "order_locks": ["tool_name", "order_id"],
         "policies": ["tool_name"], "agent_keys": ["name"],
         "agent_actions": ["agent", "external_id"]}


def column():
    return sa.Column("org_id", sa.String(32), nullable=False, server_default="default")


def set_key(table: str, columns: list[str]):
    if op.get_bind().dialect.name == "postgresql":
        old = sa.inspect(op.get_bind()).get_pk_constraint(table)["name"]
        op.drop_constraint(old, table, type_="primary")
        op.create_primary_key(f"pk_{table}", table, columns)
    else:  # SQLite can only change a key by rebuilding the table
        with op.batch_alter_table(table, recreate="always") as batch:
            batch.create_primary_key(f"pk_{table}", columns)


def upgrade():
    op.create_table(
        "organizations",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False))
    op.execute("INSERT INTO organizations (id, name, created_at) "
               "VALUES ('default', 'My organization', '1970-01-01T00:00:00+00:00')")
    op.create_table(
        "invites",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("email", sa.String(128), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("expires_at", sa.Float(), nullable=False))
    op.create_index("ix_invites_email", "invites", ["email"])
    for table in (*PLAIN, *KEYED):
        op.add_column(table, column())
        if table in PLAIN:  # the others have it at the start of their key
            op.create_index(f"ix_{table}_org_id", table, ["org_id"])
    for table, rest in KEYED.items():
        set_key(table, ["org_id", *rest])


def downgrade():
    # Only safe while there is one organization; otherwise names would collide.
    for table, rest in KEYED.items():
        set_key(table, rest)
    for table in (*PLAIN, *KEYED):
        if table in PLAIN:
            op.drop_index(f"ix_{table}_org_id", table)
        op.drop_column(table, "org_id")
    op.drop_table("invites")
    op.drop_table("organizations")
