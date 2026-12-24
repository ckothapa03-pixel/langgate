"""Bring the database schema up to date when the API starts."""
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import text

MIGRATIONS = Path(__file__).parent / "migrations"


def upgrade(connection, revision: str = "head"):
    if connection.dialect.name == "postgresql":
        # Two API instances starting together must not both migrate.
        connection.execute(text("SELECT pg_advisory_xact_lock(4822)"))
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS))
    config.attributes["connection"] = connection
    command.upgrade(config, revision)
