"""Repairs what 0026 left behind.

- An agent action an admin had already confirmed could still read as waiting for the agent,
  which offered it to the agent again.
- Attempts that only simulated were listed as done, and attempts that gave up as unknown.
"""
import sqlalchemy as sa
from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None

requests = sa.table("hitl_requests", sa.column("id"), sa.column("status"),
                    sa.column("execution_status"), sa.column("outcome_source"))
attempts = sa.table("execution_attempts", sa.column("request_id"), sa.column("outcome"),
                    sa.column("note"))


def upgrade():
    op.execute(requests.update()
               .where(requests.c.execution_status == "WAITING_FOR_AGENT",
                      requests.c.status.in_(("APPROVED", "EDITED")),
                      requests.c.outcome_source == "admin")
               .values(execution_status="DONE"))
    simulated = sa.select(requests.c.id).where(requests.c.execution_status == "SIMULATED")
    op.execute(attempts.update()
               .where(attempts.c.outcome == "DONE", attempts.c.request_id.in_(simulated))
               .values(outcome="SIMULATED"))
    op.execute(attempts.update()
               .where(attempts.c.outcome == "UNKNOWN",
                      attempts.c.note.like("%Gave up after % tries."))
               .values(outcome="EXHAUSTED"))


def downgrade():
    # Older screens do not know these two words. The repaired request status is left as it is.
    for new, old in (("SIMULATED", "DONE"), ("EXHAUSTED", "UNKNOWN")):
        op.execute(attempts.update().where(attempts.c.outcome == new).values(outcome=old))
