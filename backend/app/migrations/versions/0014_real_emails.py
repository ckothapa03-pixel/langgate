"""Accept any customer email domain: drop the starting rule that only allowed example.com"""
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

OLD = {"field": "contact.email", "rule": "allowed_domains", "value": ["example.com"]}


def upgrade():
    policies = sa.table("policies", sa.column("tool_name", sa.String), sa.column("rules", sa.JSON))
    versions = sa.table("policy_versions", sa.column("tool_name", sa.String), sa.column("rules", sa.JSON),
                        sa.column("changed_by", sa.String), sa.column("created_at", sa.String))
    connection = op.get_bind()
    for row in connection.execute(sa.select(policies)).all():
        if OLD not in row.rules:
            continue  # an admin's own list is left alone
        rules = [rule for rule in row.rules if rule != OLD]
        connection.execute(policies.update().where(policies.c.tool_name == row.tool_name)
                           .values(rules=rules))
        connection.execute(versions.insert().values(
            tool_name=row.tool_name, rules=rules, changed_by="SYSTEM",
            created_at=datetime.now(timezone.utc).isoformat()))


def downgrade():
    pass
