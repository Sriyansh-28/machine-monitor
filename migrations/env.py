"""Alembic entry point: applies the migrations to the database named in the settings."""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import text

from machine_monitor.database import make_engine, metadata
from machine_monitor.settings import Settings

config = context.config
if config.config_file_name and not config.attributes.get("quiet"):
    fileConfig(config.config_file_name, disable_existing_loggers=False)

# Any fixed number works. It stops two starting containers from migrating at the same time.
MIGRATION_LOCK = 7_910_001

if context.is_offline_mode():
    raise SystemExit("These migrations need a live database. Leave out --sql.")

engine = make_engine(config.attributes.get("database_url") or Settings().database_url)
with engine.begin() as connection:
    connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": MIGRATION_LOCK})
    context.configure(connection=connection, target_metadata=metadata)
    context.run_migrations()
engine.dispose()
