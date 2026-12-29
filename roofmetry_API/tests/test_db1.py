"""DB-1: database setup."""

import os
import subprocess
import sys
import uuid

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError

from app.db import make_engine
from app.models import DEFAULT_COMPANY_ID, Base, Company
from app.settings import normalize_database_url
from tests.conftest import API_DIR, alembic_config


def test_postgres_version_is_15_or_newer(engine):
    with engine.connect() as conn:
        version = conn.execute(text("SHOW server_version_num")).scalar_one()
    assert int(version) >= 150000


def test_tests_use_a_separate_database(main_url, migrated_url):
    main, test = make_url(main_url), make_url(migrated_url)
    assert test.database != main.database
    assert "_test_" in test.database


def test_upgrade_head_creates_default_company(session):
    company = session.get(Company, DEFAULT_COMPANY_ID)
    assert company is not None
    assert company.name == "My company"
    assert company.created_at.tzinfo is not None


def test_downgrade_base_then_upgrade_head(migrated_url):
    cfg = alembic_config(migrated_url)
    eng = make_engine(migrated_url)
    try:
        command.downgrade(cfg, "base")
        assert inspect(eng).get_table_names() == ["alembic_version"]
        command.upgrade(cfg, "head")
        with eng.connect() as conn:
            names = conn.execute(select(Company.name)).scalars().all()
        assert names == ["My company"]
    finally:
        eng.dispose()


def test_models_match_migrations(engine):
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == []


@pytest.mark.parametrize("name", ["", "x" * 121])
def test_company_name_length_is_checked(session, name):
    session.add(Company(name=name))
    with pytest.raises(IntegrityError, match="companies_name_check"):
        session.flush()


def test_new_company_gets_uuid_and_time(session):
    company = Company(name="Second company")
    session.add(company)
    session.flush()
    session.refresh(company)
    assert isinstance(company.id, uuid.UUID)
    assert company.created_at is not None


def test_password_with_special_characters_is_escaped():
    url = normalize_database_url("postgresql+psycopg://roof:ab@1:2/c@localhost:5432/roof")
    parsed = make_url(url)
    assert parsed.password == "ab@1:2/c"
    assert parsed.host == "localhost"
    assert parsed.port == 5432
    assert parsed.database == "roof"
    # An address that is already escaped stays the same.
    assert normalize_database_url(url) == url


def run_alembic_with(url: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "DATABASE_URL": url}
    return subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        check=False,
        cwd=API_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_clear_message_when_password_is_wrong(main_url):
    wrong = make_url(main_url).set(password="certainly-wrong-password")
    result = run_alembic_with(wrong.render_as_string(hide_password=False))
    assert result.returncode != 0
    assert "the password in DATABASE_URL is wrong" in result.stderr
    assert "Traceback" not in result.stderr
    assert "certainly-wrong-password" not in result.stderr


def test_clear_message_when_postgres_is_not_running(main_url):
    # Nothing listens on port 1, so this is the same as PostgreSQL being stopped.
    stopped = make_url(main_url).set(host="127.0.0.1", port=1)
    result = run_alembic_with(stopped.render_as_string(hide_password=False))
    assert result.returncode != 0
    assert "PostgreSQL is not running at 127.0.0.1:1" in result.stderr
    assert "Traceback" not in result.stderr
