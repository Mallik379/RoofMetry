"""DB-14: protection between companies.

PostgreSQL itself keeps companies apart, for the login `roof_app`. Every transaction says
which company it is for (`app.company_id`), and for a signed-in customer also which person
(`app.customer_id`). Without a company there is nothing to see. The owner of the tables,
who runs the migrations, is not limited.

A new table needs its rule in its own migration. tests/test_db14.py fails without one.

Revision ID: 0015
Revises: 0014
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.settings import get_settings

revision: str = "0015"
down_revision: str | Sequence[str] | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP = "roof_app"

COMPANY = "company_id = current_company()"
PROJECT = "EXISTS (SELECT 1 FROM projects p WHERE p.id = project_id)"
MEASUREMENT = "EXISTS (SELECT 1 FROM measurements m WHERE m.id = measurement_id)"

# Which rows belong to the current company. An inner query is itself limited by the rule of
# the table it reads, so a chain ends at the company.
RULES = {
    "companies": "id = current_company()",
    "projects": COMPANY,
    "images": PROJECT,
    "outlines": PROJECT,
    "locations": PROJECT,
    "measurements": PROJECT,
    "side_photos": PROJECT,
    "checked_values": MEASUREMENT,
    "takeoffs": MEASUREMENT,
    # The measurement has to be one of the same project.
    "reports": "EXISTS (SELECT 1 FROM measurements m WHERE m.id = measurement_id"
    " AND m.project_id = reports.project_id)"
    " OR EXISTS (SELECT 1 FROM building_groups g WHERE g.id = group_id)",
    "building_groups": COMPANY,
    "customer_prices": COMPANY,
    "websites": COMPANY,
    "requests": COMPANY,
    "api_keys": COMPANY,
    "api_usage": COMPANY,
    "idempotency_keys": COMPANY,
    "webhook_endpoints": COMPANY,
    "webhook_deliveries": "EXISTS (SELECT 1 FROM webhook_endpoints e WHERE e.id = endpoint_id)",
    # The list prices have no company; everybody signed in to a company sees them.
    "credit_prices": f"{COMPANY} OR (company_id IS NULL AND current_company() IS NOT NULL)",
    "credit_ledger": COMPANY,
    "subscriptions": COMPANY,
    "payments": COMPANY,
    "payment_accounts": COMPANY,
    # A commission belongs to the partner. The company it is about does not see it.
    "commissions": "partner_id = current_company()",
    "memberships": COMPANY,
    "login_sessions": COMPANY,
    "invites": COMPANY,
    "audit_log": COMPANY,
    "users": "EXISTS (SELECT 1 FROM memberships m WHERE m.user_id = users.id)",
}

# These belong to no company, so the app login cannot open them at all. The modules that use
# them add a function for exactly what they need.
CLOSED = ("password_resets", "emails", "payment_events", "schedules", "check_runs", "alerts")

# What a signed-in customer sees of the company. What stands below a project follows it.
OWN = {
    "projects": "customer_user_id = current_customer()",
    "requests": "customer_user_id = current_customer()",
    "payments": f"{PROJECT} OR EXISTS (SELECT 1 FROM requests r WHERE r.id = request_id)",
    "memberships": "user_id = current_customer()",
    "login_sessions": "user_id = current_customer()",
}
FOLLOWS = ("images", "outlines", "locations", "measurements", "side_photos", "checked_values")
FOLLOWS += ("takeoffs", "reports", "users", "companies", "customer_prices")

ALL = "SELECT, INSERT, UPDATE, DELETE"
RIGHTS = {table: ALL for table in RULES} | {
    # Only added, never changed.
    "measurements": "SELECT, INSERT",
    "checked_values": "SELECT, INSERT",
    "credit_ledger": "SELECT, INSERT",
    "audit_log": "SELECT, INSERT",
    # Not whether it is a partner, whose, or what share it gets.
    "companies": "SELECT, UPDATE (name, brand_colour, contact, logo_key, notify_email,"
    " customer_reports, customer_payment, auto_confirm, retention_days, closing_at)",
    # Not the platform role. New accounts are made by new_account().
    "users": "SELECT, UPDATE (email, password_hash, disabled, totp_secret, totp_on,"
    " totp_last_step, recovery_hashes)",
    "payments": "SELECT, INSERT, UPDATE",
    # Decided by the platform, not by a company.
    "credit_prices": "SELECT",
    "commissions": "SELECT",
    "credit_packs": "SELECT",
    "plans": "SELECT",
}

# The few questions that go across companies. They run with the rights of the owner, so each
# gives back only what is needed for its one purpose.
FUNCTIONS = {
    "account_for_sign_in(p_email text)": """
        RETURNS TABLE (user_id uuid, email text, password_hash text, disabled boolean)
        LANGUAGE sql STABLE AS $$
          SELECT u.id, u.email, u.password_hash, u.disabled
            FROM users u WHERE lower(u.email) = lower(p_email)
        $$""",
    "companies_of(p_user_id uuid)": """
        RETURNS TABLE (company_id uuid, name text, role text, member_since timestamptz)
        LANGUAGE sql STABLE AS $$
          SELECT c.id, c.name, m.role, m.created_at
            FROM memberships m JOIN companies c ON c.id = m.company_id
           WHERE m.user_id = p_user_id
           ORDER BY m.created_at, c.id
        $$""",
    # Who a cookie belongs to. Somebody disabled or removed from the company is nobody.
    "signed_in_person(p_token_hash bytea)": """
        RETURNS TABLE (user_id uuid, company_id uuid, email text, role text)
        LANGUAGE sql STABLE AS $$
          SELECT u.id, m.company_id, u.email, m.role
            FROM login_sessions s
            JOIN users u ON u.id = s.user_id
            JOIN memberships m ON m.user_id = u.id AND m.company_id = s.company_id
           WHERE s.token_hash = p_token_hash AND s.expires_at > now() AND NOT u.disabled
        $$""",
    # Ends one login, and clears away all that have run out.
    "end_login(p_token_hash bytea)": """
        RETURNS void LANGUAGE sql VOLATILE AS $$
          DELETE FROM login_sessions WHERE token_hash = p_token_hash OR expires_at <= now()
        $$""",
    # A new company with its owner. The first person of all takes over the default company.
    "new_account(p_company_name text, p_email text, p_password_hash text)": """
        RETURNS TABLE (new_company_id uuid, new_user_id uuid)
        LANGUAGE plpgsql VOLATILE AS $$
        DECLARE
          first_company constant uuid := '00000000-0000-0000-0000-000000000001';
        BEGIN
          -- Locked: of two first sign-ups at the same moment only one gets it.
          PERFORM 1 FROM companies WHERE id = first_company FOR UPDATE;
          IF FOUND AND NOT EXISTS (SELECT 1 FROM memberships WHERE company_id = first_company)
          THEN
            new_company_id := first_company;
            UPDATE companies SET name = p_company_name WHERE id = first_company;
          ELSE
            INSERT INTO companies (name) VALUES (p_company_name) RETURNING id INTO new_company_id;
          END IF;
          INSERT INTO users (email, password_hash) VALUES (p_email, p_password_hash)
            RETURNING id INTO new_user_id;
          INSERT INTO memberships (company_id, user_id, role)
            VALUES (new_company_id, new_user_id, 'owner');
          RETURN NEXT;
        END $$""",
    # The worker's next job, claimed as in app/preparation.py, with the company it is for.
    "take_next_project(p_stale_after interval)": """
        RETURNS TABLE (next_project_id uuid, next_company_id uuid)
        LANGUAGE sql VOLATILE AS $$
          UPDATE locations l
             SET prep_status = 'running', prep_attempts = prep_attempts + 1,
                 prep_error = NULL, prep_changed_at = now()
            FROM projects p
           WHERE p.id = l.project_id AND l.project_id = (
                   SELECT w.project_id FROM locations w
                    WHERE w.prep_status = 'queued'
                       OR (w.prep_status = 'running' AND w.prep_changed_at < now() - p_stale_after)
                    ORDER BY w.prep_changed_at LIMIT 1 FOR UPDATE SKIP LOCKED)
          RETURNING l.project_id, p.company_id
        $$""",
    # Whose website or request page this is. The key stands openly in the page.
    "company_of_website(p_public_key text)": """
        RETURNS TABLE (website_id uuid, company_id uuid) LANGUAGE sql STABLE AS $$
          SELECT w.id, w.company_id FROM websites w
           WHERE w.public_key = p_public_key AND NOT w.disabled
        $$""",
    "company_of_page(p_slug text)": """
        RETURNS TABLE (website_id uuid, company_id uuid) LANGUAGE sql STABLE AS $$
          SELECT w.id, w.company_id FROM websites w WHERE w.slug = p_slug AND NOT w.disabled
        $$""",
    "company_of_api_key(p_secret_hash bytea)": """
        RETURNS TABLE (api_key_id uuid, company_id uuid) LANGUAGE sql STABLE AS $$
          SELECT k.id, k.company_id FROM api_keys k
           WHERE k.secret_hash = p_secret_hash AND k.revoked_at IS NULL
        $$""",
    # Numbers only, for the platform page.
    "platform_counts()": """
        RETURNS TABLE (companies bigint, people bigint, projects bigint, measurements bigint,
                       waiting_jobs bigint, running_jobs bigint)
        LANGUAGE sql STABLE AS $$
          SELECT (SELECT count(*) FROM companies WHERE closed_at IS NULL),
                 (SELECT count(*) FROM users),
                 (SELECT count(*) FROM projects),
                 (SELECT count(*) FROM measurements),
                 (SELECT count(*) FROM locations WHERE prep_status = 'queued'),
                 (SELECT count(*) FROM locations WHERE prep_status = 'running')
        $$""",
}


def upgrade() -> None:
    schema = get_settings().DB_SCHEMA
    known = sa.text("SELECT 1 FROM pg_roles WHERE rolname = :name")
    if op.get_bind().execute(known, {"name": APP}).first() is None:
        raise RuntimeError(
            f"The database login {APP} does not exist yet. Run roofmetry_db/app_login.sql "
            "once as the user postgres, then try again. Nothing was changed."
        )

    for name, setting in {
        "current_company": "app.company_id",
        "current_customer": "app.customer_id",
    }.items():
        op.execute(
            f"CREATE FUNCTION {name}() RETURNS uuid LANGUAGE sql STABLE AS "
            f"$$ SELECT nullif(current_setting('{setting}', true), '')::uuid $$"
        )

    for table in (*RULES, *CLOSED):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    for table, rule in RULES.items():
        op.execute(f"CREATE POLICY same_company ON {table} USING ({rule}) WITH CHECK ({rule})")
        if table not in FOLLOWS:
            # A second rule that must hold as well. Without a line in OWN: nothing.
            own = " OR ".join(["current_customer() IS NULL", *filter(None, [OWN.get(table)])])
            op.execute(
                f"CREATE POLICY own_of_customer ON {table} AS RESTRICTIVE "
                f"USING ({own}) WITH CHECK ({own})"
            )

    op.execute(f"GRANT USAGE ON SCHEMA {schema} TO {APP}")
    for table, rights in RIGHTS.items():
        op.execute(f"GRANT {rights} ON {table} TO {APP}")
    op.execute(f"GRANT USAGE ON SEQUENCE receipt_numbers TO {APP}")

    for head, body in FUNCTIONS.items():
        # The fixed path: nobody can slip in a table of their own under the same name.
        language, sql = body.split(" AS $$", 1)
        op.execute(
            f"CREATE FUNCTION {head} {language} SECURITY DEFINER "
            f"SET search_path = {schema}, pg_temp AS $${sql}"
        )
        name, kinds = _kinds(head)
        op.execute(f"REVOKE ALL ON FUNCTION {name}({kinds}) FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {name}({kinds}) TO {APP}")


def _kinds(head: str) -> tuple[str, str]:
    """("f", "text, uuid") from "f(p_a text, p_b uuid)"."""
    name, _, rest = head.rstrip(")").partition("(")
    return name, ", ".join(part.split()[1] for part in rest.split(",") if part)


def downgrade() -> None:
    schema = get_settings().DB_SCHEMA
    for head in FUNCTIONS:
        name, kinds = _kinds(head)
        op.execute(f"DROP FUNCTION {name}({kinds})")
    for table in RULES:
        op.execute(f"DROP POLICY IF EXISTS own_of_customer ON {table}")
        op.execute(f"DROP POLICY same_company ON {table}")
    for table in (*RULES, *CLOSED):
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    # Only now that the tables are locked: REVOKE takes no lock, and PostgreSQL's own cleaning
    # of a table could then wait for us while we wait for it.
    op.execute(f"REVOKE ALL ON ALL SEQUENCES IN SCHEMA {schema} FROM {APP}")
    op.execute(f"REVOKE ALL ON ALL TABLES IN SCHEMA {schema} FROM {APP}")
    op.execute(f"REVOKE ALL ON SCHEMA {schema} FROM {APP}")
    op.execute("DROP FUNCTION current_customer()")
    op.execute("DROP FUNCTION current_company()")
