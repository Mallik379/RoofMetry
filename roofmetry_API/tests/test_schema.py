"""All tables live in the schema `roof` (DB_SCHEMA), not in `public`."""

import pytest
from pydantic import ValidationError
from sqlalchemy import text

from app.models import Base
from app.settings import Settings, get_settings

EXPECTED = {t.name for t in Base.metadata.sorted_tables} | {"alembic_version"}


def test_schema_setting_defaults_to_roof():
    assert Settings.model_fields["DB_SCHEMA"].default == "roof"
    assert get_settings().DB_SCHEMA == "roof"


def test_connections_use_the_app_schema(engine):
    with engine.connect() as conn:
        assert conn.execute(text("SELECT current_schema()")).scalar_one() == "roof"


def test_every_table_is_in_the_app_schema(engine):
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT table_schema, table_name FROM information_schema.tables "
                "WHERE table_schema NOT IN ('pg_catalog', 'information_schema')"
            )
        ).all()
    assert {name for schema, name in rows if schema == "roof"} == EXPECTED
    assert [row for row in rows if row[0] != "roof"] == []


def test_nothing_is_left_in_public(engine):
    with engine.connect() as conn:
        objects = (
            conn.execute(
                text(
                    "SELECT relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE n.nspname = 'public' "
                    "UNION ALL "
                    "SELECT proname FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                    "WHERE n.nspname = 'public'"
                )
            )
            .scalars()
            .all()
        )
    assert objects == []


def test_trigger_function_is_in_the_app_schema(engine):
    with engine.connect() as conn:
        schema = conn.execute(
            text(
                "SELECT n.nspname FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                "WHERE p.proname = 'measurements_are_final'"
            )
        ).scalar_one()
    assert schema == "roof"


@pytest.mark.parametrize("bad", ["Roof", "roof; DROP TABLE x", "1roof", "", "my-schema"])
def test_schema_name_must_be_plain(bad, monkeypatch):
    monkeypatch.setenv("DB_SCHEMA", bad)
    with pytest.raises(ValidationError, match="DB_SCHEMA must be a plain name"):
        Settings()
