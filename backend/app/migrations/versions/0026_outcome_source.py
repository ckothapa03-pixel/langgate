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
    for source, events in SOURCES:
        listed = ", ".join(f"'{event}'" for event in events)
        op.execute(f"UPDATE hitl_requests SET outcome_source = '{source}' WHERE id IN "
                   f"(SELECT request_id FROM audit_logs WHERE event_type IN ({listed}))")


def downgrade():
    with op.batch_alter_table("hitl_requests") as batch:
        batch.drop_column("outcome_source")
