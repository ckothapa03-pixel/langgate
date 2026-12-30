import os

from alembic import context
from sqlalchemy import create_engine, text

from app.db import Base


def only_our_tables(obj, name, type_, reflected, compare_to):
    # LangGraph creates and manages its own checkpoint tables.
    return not (type_ == "table" and reflected and compare_to is None)


def run(connection):
    context.configure(connection=connection, target_metadata=Base.metadata,
                      include_object=only_our_tables, render_as_batch=True)
    with context.begin_transaction():
        if connection.dialect.name == "postgresql":
            # A migration that moves data must see every organization's rows (see 0022).
            connection.execute(text("SELECT set_config('app.org', '*', true)"))
        context.run_migrations()


connection = context.config.attributes.get("connection")
if connection is not None:  # called by the API at startup
    run(connection)
else:  # called from the alembic command line
    url = os.getenv("DATABASE_URL", "sqlite:///langgate.db")
    with create_engine(url).connect() as conn:
        run(conn)
        conn.commit()
