"""All tables live in the schema `roof` (DB_SCHEMA), not in `public`."""

import pytest
from alembic import command
from alembic.script import ScriptDirectory
from pydantic import ValidationError
from sqlalchemy import text

from app.db import make_engine
from app.models import Base
from app.settings import Settings, get_settings
from tests.conftest import alembic_config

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


# --- models and migrations say the same ------------------------------------------------------


def described(conn) -> set[tuple]:
    """Every column, rule, index and sequence of the current schema, in PostgreSQL's words."""
    schema = conn.execute(text("SELECT current_schema()")).scalar_one()
    found = set()
    for kind, question in {
        "column": """
            SELECT c.relname, a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull,
                   a.attidentity::text, pg_get_expr(d.adbin, d.adrelid)
            FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
            LEFT JOIN pg_attrdef d ON d.adrelid = c.oid AND d.adnum = a.attnum
            WHERE c.relkind = 'r' AND a.attnum > 0 AND NOT a.attisdropped
              AND c.relnamespace = current_schema()::regnamespace""",
        "rule": """
            SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid) FROM pg_constraint
            WHERE contype <> 'n' AND connamespace = current_schema()::regnamespace""",
        "index": "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = current_schema()",
        "sequence": """
            SELECT sequencename, start_value FROM pg_sequences
            WHERE schemaname = current_schema()""",
    }.items():
        for row in conn.execute(text(question)):
            words = tuple(v.replace(f"{schema}.", "") if isinstance(v, str) else v for v in row)
            if "alembic_version" not in str(words):
                found.add((kind, *words))
    return found


def test_models_and_migrations_agree_on_every_rule(engine, migrated_url):
    """compare_metadata does not look at CHECK rules or most defaults. Build the tables from
    the models in a schema of their own and compare everything."""
    from_models = make_engine(migrated_url, schema="from_models")
    with engine.connect() as conn:
        real = described(conn)
    try:
        with from_models.begin() as conn:
            conn.execute(text("CREATE SCHEMA from_models"))
            Base.metadata.create_all(conn)
        with from_models.connect() as conn:
            modelled = described(conn)
    finally:
        with from_models.begin() as conn:
            conn.execute(text("DROP SCHEMA IF EXISTS from_models CASCADE"))
        from_models.dispose()
    assert len(real) > 100
    assert sorted(map(str, real - modelled)) == []
    assert sorted(map(str, modelled - real)) == []


def test_every_step_down_brings_back_the_tables_from_before(engine, migrated_url):
    cfg = alembic_config(migrated_url)
    steps = [r.revision for r in ScriptDirectory.from_config(cfg).walk_revisions()][::-1]
    before = {}
    command.downgrade(cfg, "base")
    try:
        for step in steps:
            command.upgrade(cfg, step)
            with engine.connect() as conn:
                before[step] = described(conn)
        for step in steps[-2::-1]:
            command.downgrade(cfg, step)
            with engine.connect() as conn:
                assert described(conn) == before[step], f"going down to {step}"
    finally:
        command.upgrade(cfg, "head")
