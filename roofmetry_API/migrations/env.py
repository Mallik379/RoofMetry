"""Alembic runs migrations with this file."""

from logging.config import fileConfig

from alembic import context

from app.db import DatabaseUnavailable, check_connection, make_engine
from app.models import Base
from app.settings import get_settings

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=get_settings().DATABASE_URL,
        target_metadata=target_metadata,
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
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
