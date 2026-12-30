"""Tells PostgreSQL which organization each statement is for.

The policies from migration 0022 show a transaction only the rows of the organization named in
`app.org`. With none named, they show nothing and accept nothing. So a query that skips the
application's own filter, including hand written SQL, still cannot reach another organization.

PostgreSQL never applies these rules to a superuser, which is what the standard container gives
the application. So such a connection steps down to a role without that power for each
transaction. No extra password is needed.
"""
from sqlalchemy import event, text

from . import tenant

ROLE = "langgate_app"


def prepare(connection) -> bool:
    """Run once at startup, after migrating. Returns True if transactions must step down."""
    bypasses = connection.execute(text(
        "SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user")).scalar()
    if not bypasses:
        return False  # the policies already apply to this user
    if not connection.execute(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": ROLE}).scalar():
        connection.execute(text(f"CREATE ROLE {ROLE} NOLOGIN NOSUPERUSER NOBYPASSRLS"))
    # Granted at every start, so a restored database works too.
    connection.execute(text(f"GRANT {ROLE} TO current_user"))
    connection.execute(text(f"GRANT USAGE ON SCHEMA public TO {ROLE}"))
    connection.execute(text(
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {ROLE}"))
    connection.execute(text(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {ROLE}"))
    return True


def install(engine, step_down: bool):
    """Before each statement, make the database agree with `tenant.current`."""
    target = engine.sync_engine

    @event.listens_for(target, "begin")
    @event.listens_for(target, "rollback_savepoint")
    def forget(connection, *args):
        connection.info.pop("app.org", None)  # the setting ended with the transaction

    @event.listens_for(target, "before_cursor_execute")
    def apply(connection, cursor, statement, parameters, context, executemany):
        value = tenant.current.get() or ""
        if connection.info.get("app.org") == value:
            return
        other = connection.connection.cursor()
        try:
            if step_down:
                other.execute(f"SET LOCAL ROLE {ROLE}")
            other.execute("SELECT set_config('app.org', %s, true)", (value,))
        finally:
            other.close()
        connection.info["app.org"] = value
