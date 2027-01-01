"""Test fixtures.

Every test run creates its own database `<main name>_test_<random>` and removes it
afterwards. Tests never connect to the main database from DATABASE_URL.
"""

import os
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.accounts import COOKIE
from app.db import make_engine
from app.models import DEFAULT_COMPANY_ID, LoginSession, Membership, User
from app.settings import get_settings
from app.tokens import new_login_token

# The test client speaks plain http.
os.environ["ENVIRONMENT"] = "development"
# Only for the tests. Never send a real email from a test.
os.environ["SECRET_KEY"] = "tests-only-tests-only-tests-only-tests"
os.environ["SMTP_HOST"] = ""
os.environ["CLAMAV_HOST"] = ""
os.environ["ALACHUA_PHOTOS"] = "false"
# Tests never pay, whatever stands in `.env`.
os.environ["AI_SERVICE"] = os.environ["AI_API_KEY"] = ""  # and never ask an AI service
for _name in ("STRIPE_SECRET_KEY", "RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET", "BILLING_ENABLED"):
    os.environ[_name] = "false" if _name == "BILLING_ENABLED" else ""
os.environ["APP_URL"] = "http://localhost:5173"

API_DIR = Path(__file__).resolve().parent.parent


def drop_database(conn, name: str, attempts: int = 20) -> None:
    """Drop a test database.

    Right after the tests, a PostgreSQL background process (such as autovacuum) may
    still be connected. The user `roof` may not stop it, so wait and try again.
    """
    for attempt in range(attempts):
        try:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
            return
        except DBAPIError:
            if attempt == attempts - 1:
                others = (
                    conn.execute(
                        text("SELECT backend_type FROM pg_stat_activity WHERE datname = :n"),
                        {"n": name},
                    )
                    .scalars()
                    .all()
                )
                raise RuntimeError(
                    f"Could not remove the test database {name}. Still connected: {others}. "
                    "It is removed at the next test run."
                ) from None
            time.sleep(0.5)


@pytest.fixture(scope="session")
def main_url() -> str:
    return get_settings().DATABASE_URL


@pytest.fixture(scope="session")
def test_db_url(main_url: str) -> Iterator[str]:
    main = make_url(main_url)
    name = f"{main.database}_test_{uuid.uuid4().hex[:8]}"
    assert name != main.database
    admin = make_engine(main.set(database="postgres").render_as_string(False))
    admin = admin.execution_options(isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        # Remove test databases left by an earlier run that was stopped halfway.
        stale = conn.execute(
            text("SELECT datname FROM pg_database WHERE datname ~ :pattern"),
            {"pattern": f"^{main.database}_test_[0-9a-f]{{8}}$"},
        ).scalars()
        for old in list(stale):
            drop_database(conn, old)
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    try:
        yield main.set(database=name).render_as_string(hide_password=False)
    finally:
        with admin.connect() as conn:
            drop_database(conn, name)
        admin.dispose()


def alembic_config(url: str) -> Config:
    cfg = Config(str(API_DIR / "alembic.ini"))
    cfg.attributes["database_url"] = url
    return cfg


@pytest.fixture(scope="session")
def migrated_url(test_db_url: str) -> str:
    command.upgrade(alembic_config(test_db_url), "head")
    return test_db_url


@pytest.fixture(scope="session")
def engine(migrated_url: str) -> Iterator[Engine]:
    eng = make_engine(migrated_url)
    yield eng
    eng.dispose()


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    """A session whose changes are rolled back after the test."""
    with engine.connect() as conn:
        trans = conn.begin()
        with Session(bind=conn, join_transaction_mode="create_savepoint") as s:
            yield s
        trans.rollback()


@pytest.fixture
def sign_in(engine: Engine) -> Iterator:
    """Signs a test client in as the owner of a company (the default one)."""
    made = []

    def make(client, company_id: uuid.UUID = DEFAULT_COMPANY_ID):
        token, token_hash = new_login_token()
        with Session(engine) as s:
            email = f"{uuid.uuid4().hex}@example.com"
            user = User(email=email, password_hash="x")
            s.add(user)
            s.flush()
            made.append(user.id)
            ends = datetime.now(UTC) + timedelta(hours=1)
            s.add(Membership(company_id=company_id, user_id=user.id, role="owner"))
            s.add(
                LoginSession(
                    token_hash=token_hash, user_id=user.id, company_id=company_id, expires_at=ends
                )
            )
            s.commit()
        client.cookies.set(COOKIE, token)
        return client

    yield make
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM users WHERE id = ANY(:ids)"), {"ids": made})
