"""Who says what happened to an approved action.

Filled in for older rows where the audit log shows it. Older actions carried out by LangGate
itself stay empty: nothing recorded whether an action service was set at the time.
"""
import sqlalchemy as sa
from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None

# Later ones win: an admin's check settles a request whatever came before.
SOURCES = (("service", ("RECONCILED",)), ("agent", ("AGENT_EXECUTED", "AGENT_FAILED")),
           ("admin", ("CONFIRMED_DONE", "CONFIRMED_NOT_DONE")))


def upgrade():
    op.add_column("hitl_requests", sa.Column("outcome_source", sa.String(16), nullable=True))
    requests = sa.table("hitl_requests", sa.column("id"), sa.column("outcome_source"))
    audit = sa.table("audit_logs", sa.column("request_id"), sa.column("event_type"))
    for source, events in SOURCES:
        found = sa.select(audit.c.request_id).where(audit.c.event_type.in_(events))
        op.execute(requests.update().where(requests.c.id.in_(found)).values(outcome_source=source))


def downgrade():
    with op.batch_alter_table("hitl_requests") as batch:
        batch.drop_column("outcome_source")
