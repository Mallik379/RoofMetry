"""Alembic runs migrations with this file."""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import text

from app.db import DatabaseUnavailable, check_connection, make_engine
from app.models import Base
from app.settings import get_settings

config = context.config
if config.config_file_name is not None:
    # Keep the app's own loggers working when migrations run inside the app or tests.
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=get_settings().DATABASE_URL,
        target_metadata=target_metadata,
        version_table_schema=get_settings().DB_SCHEMA,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    # Tests pass their own database address; otherwise DATABASE_URL from .env.
    url = config.attributes.get("database_url") or get_settings().DATABASE_URL
    engine = make_engine(url)
    try:
        check_connection(engine)
    except DatabaseUnavailable as error:
        raise SystemExit(f"ERROR: {error}") from None
    schema = get_settings().DB_SCHEMA
    with engine.connect() as connection:
        # The schema must exist before Alembic writes its version table there.
        connection.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema}"'))
        connection.commit()
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            version_table_schema=schema,
        )
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
