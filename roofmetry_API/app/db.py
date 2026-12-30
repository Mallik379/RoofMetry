"""Database engine, sessions and clear connection errors."""

import uuid
from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from app.settings import get_settings


class DatabaseUnavailable(RuntimeError):
    """The database cannot be reached. The message says what to do."""


def explain_connection_error(url: str, error: Exception) -> str:
    """Turn a driver error into one sentence a person can act on."""
    u = make_url(url)
    where = f"{u.host or 'localhost'}:{u.port or 5432}"
    raw = str(getattr(error, "orig", error)).lower()
    if "password authentication failed" in raw or "no password supplied" in raw:
        return (
            f"PostgreSQL at {where} refused the user '{u.username}': the password "
            "in DATABASE_URL is wrong. Check the file .env."
        )
    if f'database "{(u.database or "").lower()}" does not exist' in raw:
        return (
            f"PostgreSQL at {where} is running, but the database '{u.database}' "
            "does not exist. Create it, or fix the name in DATABASE_URL."
        )
    if "role" in raw and "does not exist" in raw:
        return (
            f"PostgreSQL at {where} has no user '{u.username}'. "
            "Create it, or fix the user in DATABASE_URL."
        )
    if (
        "connection refused" in raw
        or "could not connect" in raw
        or "connection failed" in raw
        or "timeout" in raw
        or "could not translate host name" in raw
    ):
        return (
            f"PostgreSQL is not running at {where}, or it cannot be reached. "
            "Start PostgreSQL, or fix the host and port in DATABASE_URL."
        )
    return f"Cannot connect to PostgreSQL at {where}: {raw.strip()}"


def make_engine(url: str | None = None, schema: str | None = None) -> Engine:
    """An engine whose connections see only the app schema (DB_SCHEMA, `roof`).

    Unqualified table names resolve there, so tables are created and read in that
    schema and never in `public`. PostgreSQL's built-in functions stay available.
    """
    settings = get_settings()
    return create_engine(
        url or settings.DATABASE_URL,
        pool_pre_ping=True,
        hide_parameters=True,  # errors are logged, and values may hold an address
        connect_args={
            "connect_timeout": 5,
            "options": f"-c search_path={schema or settings.DB_SCHEMA}",
        },
    )


def check_connection(engine: Engine) -> None:
    """Connect once. Raise DatabaseUnavailable with a clear message if that fails."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except OperationalError as error:
        raise DatabaseUnavailable(
            explain_connection_error(engine.url.render_as_string(False), error)
        ) from None


@lru_cache
def get_engine() -> Engine:
    return make_engine()


@lru_cache
def _session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


def get_session() -> Iterator[Session]:
    """One session per unit of work, closed afterwards."""
    with _session_factory()() as session:
        yield session


def act_for(session: Session, company_id: uuid.UUID, customer_id: uuid.UUID | None = None) -> None:
    """Say which company this transaction is for, and for a signed-in customer also who.

    PostgreSQL then shows the login `roof_app` nothing else (DB-14). It lasts until the next
    commit or rollback. For the owner of the tables it changes nothing."""
    session.execute(
        text(
            "SELECT set_config('app.company_id', :company, true),"
            " set_config('app.customer_id', :customer, true)"
        ),
        {"company": str(company_id), "customer": str(customer_id or "")},
    )
