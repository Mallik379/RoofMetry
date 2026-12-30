"""DB-14: PostgreSQL keeps companies apart, for the login `roof_app`."""

import re
import uuid
from datetime import timedelta

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.db import act_for
from app.models import DEFAULT_COMPANY_ID
from tests.conftest import alembic_config

APP = "roof_app"

# No company's data: what is for sale is the same for everybody.
SAME_FOR_ALL = {"credit_packs", "plans"}
# The app login cannot open these at all.
CLOSED = {"password_resets", "emails", "payment_events", "schedules", "check_runs", "alerts"}
CLOSED |= {"file_deletions"}
ONLY_ADDED = ("measurements", "checked_values", "credit_ledger", "audit_log")

# One row per table for one company. `:c` is the company, `:n` a text that differs per
# company, the others are ids. A new table has to get its line here.
ROWS = {
    "companies": "(id, name) VALUES (:c, :n)",
    "users": "(id, email, password_hash) VALUES (:user, :n || '@example.com', 'hash')",
    "memberships": "(company_id, user_id, role) VALUES (:c, :user, 'customer')",
    "login_sessions": "(token_hash, user_id, company_id, expires_at)"
    " VALUES (:n ::text::bytea, :user, :c, now() + interval '1 day')",
    "invites": "(company_id, email, role, token_hash, expires_at)"
    " VALUES (:c, 'x@example.com', 'staff', :n ::text::bytea, now())",
    "audit_log": "(company_id, actor, action) VALUES (:c, 'x', 'x')",
    "building_groups": "(id, company_id, name) VALUES (:grp, :c, :n)",
    "projects": "(id, company_id, name, customer_user_id) VALUES (:project, :c, :n, :user)",
    "images": "(project_id, source_kind, file_name, storage_key, sha256, width_px, height_px)"
    " VALUES (:project, 'photo', 'a.png', :n, 'x', 10, 10)",
    "outlines": "(project_id, data, result) VALUES (:project, '{}', '{}')",
    "locations": "(project_id, label, lon, lat, match, geocoder)"
    " VALUES (:project, :n, 1, 1, 'exact', 'x')",
    "measurements": "(id, project_id, version, engine_version, outline, result, plan_area_m2,"
    " area_m2, estimated_share, confirmed_by)"
    " VALUES (:measurement, :project, 1, '1', '{}', '{}', 1, 1, 0, :user)",
    "side_photos": "(project_id, side, storage_key) VALUES (:project, 'north', :n)",
    "checked_values": "(measurement_id, key, value, unit, note)"
    " VALUES (:measurement, 'k', 1, 'm', 'on site')",
    "takeoffs": "(measurement_id, product, result) VALUES (:measurement, 'gutter', '{}')",
    "reports": "(project_id, measurement_id, product, version, storage_key, sha256, size_bytes)"
    " VALUES (:project, :measurement, 'roof', 1, :n, 'x', 1)",
    "customer_prices": "VALUES (:c, 'roof', 'USD', 100)",
    "websites": "(id, company_id, kind, slug, public_key, verify_token)"
    " VALUES (:website, :c, 'page', :n, :n, 'x')",
    "requests": "(id, company_id, customer_user_id, products, address, contact_name,"
    " contact_email, consent_at)"
    " VALUES (:request, :c, :user, '{roof}', 'x', 'x', 'x@example.com', now())",
    "api_keys": "(company_id, name, prefix, secret_hash, scopes)"
    " VALUES (:c, 'x', 'x', :n ::text::bytea, '{}')",
    "api_usage": "VALUES (:c, current_date, 1)",
    "idempotency_keys": "(company_id, key, request_hash) VALUES (:c, 'k', 'x')",
    "webhook_endpoints": "(id, company_id, url) VALUES (:endpoint, :c, 'https://example.com')",
    "webhook_deliveries": "(endpoint_id, event, payload) VALUES (:endpoint, 'x', '{}')",
    "plans": "(id, title, period, credits, currency, amount_minor)"
    " VALUES (:n, 'x', 'month', 1, 'USD', 1)",
    "credit_packs": "(id, credits, currency, amount_minor) VALUES (:n, 1, 'USD', 1)",
    "credit_prices": "(company_id, product, credits) VALUES (:c, 'roof', 1)",
    "credit_ledger": "(company_id, delta, reason, ref) VALUES (:c, 5, 'grant', 'x')",
    "subscriptions": "(company_id, plan_id, provider, provider_ref) VALUES (:c, :n, 'stripe', :n)",
    "payments": "(id, company_id, kind, provider, provider_ref, project_id, currency,"
    " amount_minor) VALUES (:payment, :c, 'customer', 'stripe', :n, :project, 'USD', 1)",
    "payment_accounts": "VALUES (:c, 'stripe', :n)",
    "commissions": "(payment_id, partner_id, company_id, currency, basis_minor, rate_bp,"
    " amount_minor) VALUES (:payment, :c, :c, 'USD', 1, 1, 1)",
    "password_resets": "(token_hash, user_id, expires_at) VALUES (:n ::text::bytea, :user, now())",
    "emails": "(to_email, subject, body) VALUES (:n, 'x', 'x')",
    "payment_events": "(provider, event_id, type, payload) VALUES ('stripe', :n, 'x', '{}')",
    "schedules": "(name, every) VALUES (:n, '1 day')",
    "check_runs": "(name, status, output, ms) VALUES (:n, 'ok', '{}', 1)",
    "alerts": "(source, detail) VALUES (:n, '{}')",
    "exports": "(company_id) VALUES (:c)",
    "file_deletions": "(storage_key) VALUES (:n)",
    "ai_checks": "(project_id, revision, service, model) VALUES (:project, 1, 'claude', 'x')",
}
PROTECTED = sorted(set(ROWS) - SAME_FOR_ALL - CLOSED)
IDS = ("user", "grp", "project", "measurement", "website", "request", "endpoint", "payment")


class Firm:
    def __init__(self, session: Session, name: str) -> None:
        self.c = uuid.uuid4()
        self.n = f"{name}-{self.c.hex[:8]}"
        self.ids = {key: uuid.uuid4() for key in IDS} | {"c": self.c, "n": self.n}
        for table in ROWS:
            session.execute(*self.insert(table))

    def insert(self, table: str):
        sql = f"INSERT INTO {table} {ROWS[table]}"
        used = {key: v for key, v in self.ids.items() if re.search(rf"(?<!:):{key}\b", sql)}
        return text(sql), used


def as_app(session: Session, firm: Firm | None = None, customer=None) -> None:
    """From here on this transaction is the app login's."""
    session.execute(text(f"SET LOCAL ROLE {APP}"))
    if firm:
        act_for(session, firm.c, customer)


def refused(session: Session, sql, values=None) -> str:
    with pytest.raises(DBAPIError) as error, session.begin_nested():
        session.execute(text(sql) if isinstance(sql, str) else sql, values or {})
    return str(error.value.orig)


@pytest.fixture
def firms(session):
    return Firm(session, "ash"), Firm(session, "birch")


def count(session, table) -> int:
    return session.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()


# --- the login itself -----------------------------------------------------------------------


def test_the_app_login_has_no_power_of_its_own(session):
    row = session.execute(
        text(
            "SELECT rolsuper, rolbypassrls, rolcreaterole, rolcreatedb, rolreplication,"
            " pg_has_role(oid, current_user, 'MEMBER'),"
            " (SELECT count(*) FROM pg_class WHERE relowner = r.oid),"
            " (SELECT count(*) FROM pg_auth_members WHERE member = r.oid)"
            f" FROM pg_roles r WHERE rolname = '{APP}'"
        )
    ).one()
    assert tuple(row) == (False,) * 6 + (0, 0)


def test_the_app_login_cannot_switch_the_protection_off(session, firms):
    as_app(session, firms[1])
    for sql in (
        "ALTER TABLE projects DISABLE ROW LEVEL SECURITY",
        "DROP POLICY same_company ON projects",
        "CREATE POLICY all_of_it ON projects USING (true)",
        "TRUNCATE projects",
        "CREATE TABLE mine (id int)",
        "SELECT * FROM alembic_version",
    ):
        assert re.search("must be owner|permission denied", refused(session, sql)), sql
    session.execute(text("SET LOCAL row_security = off"))
    assert "row-level security" in refused(session, "SELECT * FROM projects")


# --- Done when: every table, also a new one --------------------------------------------------


def unprotected(session) -> list[str]:
    """Tables of the app whose rows PostgreSQL would show to everybody."""
    return (
        session.execute(
            text(
                "SELECT relname FROM pg_class WHERE relkind IN ('r', 'p') AND NOT relrowsecurity"
                " AND relnamespace = current_schema()::regnamespace"
                " AND relname <> 'alembic_version' AND relname <> ALL(:same) ORDER BY 1"
            ),
            {"same": sorted(SAME_FOR_ALL)},
        )
        .scalars()
        .all()
    )


def test_every_table_has_a_rule_and_a_place_in_these_tests(session):
    tables = session.execute(
        text(
            "SELECT relname FROM pg_class WHERE relkind IN ('r', 'p', 'v', 'm')"
            " AND relnamespace = current_schema()::regnamespace AND relname <> 'alembic_version'"
        )
    ).scalars()
    assert set(tables) == set(ROWS)
    assert unprotected(session) == []


def test_a_new_table_without_a_rule_is_noticed(session):
    session.execute(text("CREATE TABLE forgotten (company_id uuid)"))
    assert unprotected(session) == ["forgotten"]


@pytest.mark.parametrize("table", PROTECTED)
def test_without_a_company_there_is_nothing(session, firms, table):
    assert count(session, table) >= 2
    as_app(session)
    assert count(session, table) == 0


@pytest.mark.parametrize("table", PROTECTED)
def test_a_company_sees_its_own_rows_only(session, firms, table):
    ash, birch = firms
    # xmin and ctid name a row of any table.
    where = text(f"SELECT ctid::text FROM {table}")
    before = set(session.execute(where).scalars())
    as_app(session, ash)
    of_ash = set(session.execute(where).scalars())
    act_for(session, birch.c)
    of_birch = set(session.execute(where).scalars())
    assert len(of_ash) == len(of_birch) == 1
    assert not of_ash & of_birch
    assert of_ash | of_birch <= before


@pytest.mark.parametrize("table", PROTECTED)
def test_a_company_cannot_write_into_another(session, firms, table):
    """The same row again, or a new one: always refused by a rule or a missing right, before
    any other check of the table could answer."""
    ash, birch = firms
    as_app(session, birch)
    sql, values = ash.insert(table)
    assert re.search("row-level security|permission denied", refused(session, sql, values))


@pytest.mark.parametrize("table", PROTECTED)
def test_changes_and_deletions_do_not_reach_another_company(session, firms, table):
    ash, birch = firms
    right = text("SELECT has_table_privilege(:r, :t, :p)")
    may_delete = session.execute(right, {"r": APP, "t": table, "p": "DELETE"}).scalar_one()
    column = session.execute(
        text(
            "SELECT attname FROM pg_attribute WHERE attrelid = CAST(:t AS regclass) AND attnum > 0"
            " AND NOT attisdropped AND has_column_privilege(:r, attrelid, attnum, 'UPDATE')"
            " AND attidentity = '' ORDER BY attnum LIMIT 1"
        ),
        {"t": table, "r": APP},
    ).scalar_one_or_none()
    of_ash = text(f"SELECT ctid::text, md5(t::text) FROM {table} t")
    as_app(session, ash)
    before = session.execute(of_ash).all()
    act_for(session, birch.c)
    if column:
        changed = session.execute(text(f"UPDATE {table} SET {column} = {column}")).rowcount
        assert changed == 1
    if may_delete:
        with session.begin_nested() as step:
            assert session.execute(text(f"DELETE FROM {table}")).rowcount == 1
            act_for(session, ash.c)
            assert session.execute(of_ash).all() == before
            step.rollback()
    act_for(session, ash.c)
    assert session.execute(of_ash).all() == before


@pytest.mark.parametrize("table", sorted(CLOSED))
def test_tables_of_no_company_stay_closed(session, firms, table):
    as_app(session, firms[0])
    assert "permission denied" in refused(session, f"SELECT * FROM {table}")
    assert "permission denied" in refused(session, *firms[0].insert(table))


def test_a_row_cannot_be_given_to_another_company(session, firms):
    ash, birch = firms
    as_app(session, birch)
    move = "UPDATE projects SET company_id = :c"
    assert "row-level security" in refused(session, move, {"c": ash.c})


def test_the_company_is_forgotten_with_the_transaction(engine):
    with Session(engine) as s:
        act_for(s, DEFAULT_COMPANY_ID)
        assert s.execute(text("SELECT current_company()")).scalar_one() == DEFAULT_COMPANY_ID
        s.commit()
        assert s.execute(text("SELECT current_company()")).scalar_one() is None


# --- Done when: confirmed measurements and the ledger --------------------------------------------


@pytest.mark.parametrize("table", ONLY_ADDED)
def test_history_can_only_be_added_to(session, firms, table):
    ash = firms[0]
    rights = text("SELECT has_any_column_privilege(:r, :t, 'UPDATE')")
    assert session.execute(rights, {"r": APP, "t": table}).scalar_one() is False
    as_app(session, ash)
    for sql in (f"UPDATE {table} SET created_at = now()", f"DELETE FROM {table}"):
        assert "permission denied" in refused(session, sql)
    again = {
        "measurements": ROWS["measurements"]
        .replace(":measurement", "gen_random_uuid()")
        .replace("1, '1'", "2, '1'"),
        "credit_ledger": ROWS["credit_ledger"].replace("'x'", "'y'"),
    }.get(table, ROWS[table])
    used = {k: v for k, v in ash.ids.items() if re.search(rf"(?<!:):{k}\b", again)}
    session.execute(text(f"INSERT INTO {table} {again}"), used)
    assert count(session, table) == 2


def test_a_deleted_person_leaves_the_measurement(session, firms):
    ash = firms[0]
    session.execute(text("DELETE FROM users WHERE id = :u"), {"u": ash.ids["user"]})
    as_app(session, ash)
    row = session.execute(text("SELECT id, confirmed_by FROM measurements")).one()
    assert tuple(row) == (ash.ids["measurement"], None)


def test_the_app_can_delete_a_project_with_its_measurements(session, firms):
    as_app(session, firms[0])
    session.execute(text("DELETE FROM projects"))
    assert count(session, "measurements") == 0
    act_for(session, firms[1].c)
    assert count(session, "measurements") == 1


def test_a_report_needs_a_measurement_of_its_own_project(session, firms):
    ash = firms[0]
    other = session.execute(
        text("INSERT INTO projects (company_id, name) VALUES (:c, 'other') RETURNING id"),
        {"c": ash.c},
    ).scalar_one()
    as_app(session, ash)
    sql, values = ash.insert("reports")
    assert "row-level security" in refused(session, sql, values | {"project": other})


def test_nobody_makes_themselves_important(session, firms):
    as_app(session, firms[0])
    for sql in (
        "UPDATE users SET platform_role = 'super_admin'",
        "UPDATE companies SET commission_bp = 10000",
        "UPDATE companies SET is_partner = true",
        "UPDATE credit_prices SET credits = 0",
    ):
        assert "permission denied" in refused(session, sql)


def test_list_prices_are_for_everybody(session, firms):
    session.execute(text("DELETE FROM credit_prices WHERE company_id IS NULL"))
    session.execute(text("INSERT INTO credit_prices (product, credits) VALUES ('roof', 9)"))
    as_app(session)
    assert count(session, "credit_prices") == 0
    act_for(session, firms[0].c)
    assert count(session, "credit_prices") == 2


# --- the stricter rule for customers -------------------------------------------------------------


def test_a_customer_sees_only_their_own(session, firms):
    ash = firms[0]
    # Another customer of the same company, with one row in every table a person can own.
    values = {"c": ash.c, "u": uuid.uuid4(), "p": uuid.uuid4()}
    for sql in (
        "INSERT INTO users (id, email, password_hash) VALUES (:u, 'second@example.com', 'x')",
        "INSERT INTO memberships (company_id, user_id, role) VALUES (:c, :u, 'customer')",
        "INSERT INTO projects (id, company_id, name, customer_user_id) VALUES (:p, :c, 'x', :u)",
        "INSERT INTO projects (company_id, name) VALUES (:c, 'nobody''s')",
        "INSERT INTO outlines (project_id, data, result) VALUES (:p, '{}', '{}')",
        (
            "INSERT INTO requests (company_id, customer_user_id, products, address, contact_name,"
            " contact_email, consent_at) VALUES (:c, :u, '{roof}', 'x', 'x', 'x', now())"
        ),
        (
            "INSERT INTO payments (company_id, kind, provider, project_id, currency, amount_minor)"
            " VALUES (:c, 'customer', 'stripe', :p, 'USD', 1)"
        ),
        (
            "INSERT INTO payments (company_id, kind, provider, currency, amount_minor)"
            " VALUES (:c, 'platform', 'stripe', 'USD', 1)"
        ),
    ):
        used = {k: v for k, v in values.items() if re.search(rf":{k}\b", sql)}
        session.execute(text(sql), used)
    as_app(session, ash)
    assert (count(session, "projects"), count(session, "payments")) == (3, 3)

    act_for(session, ash.c, ash.ids["user"])
    seen = {table: count(session, table) for table in PROTECTED}
    assert {t for t, n in seen.items() if n} == {
        *("projects", "images", "outlines", "locations", "measurements", "side_photos"),
        *("checked_values", "takeoffs", "reports", "requests", "payments", "customer_prices"),
        *("companies", "users", "memberships", "login_sessions"),
    }
    assert max(seen.values()) == 1
    assert session.execute(text("SELECT id FROM projects")).scalars().all() == [ash.ids["project"]]
    assert session.execute(text("SELECT id FROM users")).scalars().all() == [ash.ids["user"]]

    act_for(session, firms[1].c, ash.ids["user"])  # not their company
    assert count(session, "projects") == count(session, "requests") == 0


# --- the questions that go across companies ------------------------------------------------------


def ask(session, call, **values):
    return [tuple(row) for row in session.execute(text(f"SELECT * FROM {call}"), values)]


def test_functions_have_a_fixed_path_and_are_for_the_app_only(session):
    rows = session.execute(
        text(
            "SELECT proname, proconfig::text, has_function_privilege('roof_app', oid, 'EXECUTE'),"
            " EXISTS (SELECT 1 FROM aclexplode(coalesce(proacl, acldefault('f', proowner))) a"
            "         WHERE a.grantee = 0)"
            " FROM pg_proc WHERE pronamespace = current_schema()::regnamespace AND prosecdef"
        )
    ).all()
    assert len(rows) == 10
    for name, config, app, everybody in rows:
        assert config == '{"search_path=roof, pg_temp"}', name
        assert (app, everybody) == (True, False), name


def test_sign_in_works_without_a_company(session, firms):
    ash = firms[0]
    user, email = ash.ids["user"], f"{ash.n}@example.com"
    as_app(session)
    assert ask(session, "account_for_sign_in(:e)", e=email.upper()) == [
        (user, email, "hash", False)
    ]
    assert ask(session, "account_for_sign_in(:e)", e="nobody@example.com") == []
    [(company, name, role, _)] = ask(session, "companies_of(:u)", u=user)
    assert (company, name, role) == (ash.c, ash.n, "customer")
    token = ash.n.encode()
    assert ask(session, "signed_in_person(:t)", t=token) == [(user, ash.c, email, "customer")]
    session.execute(text("SELECT end_login(:t)"), {"t": token})
    assert ask(session, "signed_in_person(:t)", t=token) == []
    act_for(session, firms[1].c)
    assert count(session, "login_sessions") == 1  # the other firm's login stays


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE users SET disabled = true WHERE id = :user",
        "DELETE FROM memberships WHERE user_id = :user",
        "UPDATE login_sessions SET expires_at = now() WHERE user_id = :user",
    ],
)
def test_somebody_shut_out_is_nobody(session, firms, sql):
    session.execute(text(sql), {"user": firms[0].ids["user"]})
    as_app(session)
    assert ask(session, "signed_in_person(:t)", t=firms[0].n.encode()) == []


def test_new_accounts(session, firms):
    session.execute(
        text("DELETE FROM memberships WHERE company_id = :c"), {"c": DEFAULT_COMPANY_ID}
    )
    as_app(session)
    make = "new_account(:n, :e, 'hash')"
    [(first, _)] = ask(session, make, n="First", e="first@example.com")
    [(second, user)] = ask(session, make, n="Second", e="second@example.com")
    assert first == DEFAULT_COMPANY_ID != second
    assert [row[:3] for row in ask(session, "companies_of(:u)", u=user)] == [
        (second, "Second", "owner")
    ]
    act_for(session, first)
    assert ask(session, "companies WHERE name = 'First'")
    again = "SELECT * FROM new_account('Third', 'SECOND@example.com', 'hash')"
    assert "users_email" in refused(session, again)


def test_the_worker_gets_the_next_job_with_its_company(session, firms):
    ash, birch = firms
    session.execute(
        text("UPDATE locations SET prep_changed_at = now() - interval '1 hour' WHERE label = :n"),
        {"n": birch.n},
    )
    session.execute(
        text("DELETE FROM locations WHERE label NOT IN (:a, :b)"), {"a": ash.n, "b": birch.n}
    )
    as_app(session)
    call, stale = "take_next_project(:s)", timedelta(minutes=10)
    assert ask(session, call, s=stale) == [(birch.ids["project"], birch.c)]
    assert ask(session, call, s=stale) == [(ash.ids["project"], ash.c)]
    assert ask(session, call, s=stale) == []
    assert len(ask(session, call, s=timedelta(minutes=-1))) == 1  # a worker that died
    act_for(session, birch.c)
    assert session.execute(text("SELECT prep_status FROM locations")).scalar_one() == "running"


def test_two_workers_never_take_the_same_job(engine):
    with Session(engine) as s, Session(engine) as one, Session(engine) as two:
        firm = Firm(s, "cedar")
        s.commit()
        try:
            as_app(one)
            as_app(two)
            stale = {"s": timedelta(minutes=10)}
            assert ask(one, "take_next_project(:s)", **stale) == [(firm.ids["project"], firm.c)]
            assert ask(two, "take_next_project(:s)", **stale) == []
        finally:
            one.rollback()
            two.rollback()
            for table in (*CLOSED, "commissions", "payments"):
                s.execute(text(f"DELETE FROM {table}"))
            s.execute(text("DELETE FROM companies WHERE id = :c"), {"c": firm.c})
            s.execute(text("DELETE FROM users WHERE id = :u"), {"u": firm.ids["user"]})
            for table in SAME_FOR_ALL:
                s.execute(text(f"DELETE FROM {table}"))
            s.commit()


def test_keys_lead_to_their_company(session, firms):
    ash = firms[0]
    calls = {
        "company_of_website(:k)": ash.n,
        "company_of_page(:k)": ash.n,
        "company_of_api_key(:k)": ash.n.encode(),
    }
    session.execute(text(f"SET LOCAL ROLE {APP}"))
    for call, key in calls.items():
        [(_, company)] = ask(session, call, k=key)
        assert company == ash.c
        assert ask(session, call, k=key[:-1]) == []
    act_for(session, ash.c)
    session.execute(text("UPDATE websites SET disabled = true"))
    session.execute(text("UPDATE api_keys SET revoked_at = now()"))
    for call, key in calls.items():
        assert ask(session, call, k=key) == []


def test_the_platform_page_gets_numbers_only(session, firms):
    real = [count(session, t) for t in ("companies", "users", "projects", "measurements")]
    as_app(session)
    [row] = ask(session, "platform_counts()")
    assert list(row[:4]) == real
    assert all(isinstance(value, int) for value in row)


# --- the migration -------------------------------------------------------------------------------


def test_down_takes_everything_away_again(engine, migrated_url):
    left = text(
        "SELECT (SELECT count(*) FROM pg_policies WHERE schemaname = 'roof'),"
        " (SELECT count(*) FROM pg_class WHERE relrowsecurity),"
        " (SELECT count(*) FROM information_schema.role_table_grants WHERE grantee = 'roof_app'),"
        " (SELECT count(*) FROM information_schema.column_privileges WHERE grantee = 'roof_app'),"
        " (SELECT count(*) FROM pg_proc WHERE pronamespace = 'roof'::regnamespace),"
        " has_schema_privilege('roof_app', 'roof', 'USAGE')::int"
    )
    cfg = alembic_config(migrated_url)
    command.downgrade(cfg, "0014")
    try:
        with engine.connect() as conn:
            assert tuple(conn.execute(left).one()) == (0, 0, 0, 0, 1, 0)
    finally:
        command.upgrade(cfg, "head")
