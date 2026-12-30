"""API-36: exports of a company's data, files that still have to be deleted, and which
company an email belongs to, so it can be erased.

Revision ID: 0019
Revises: 0018
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0019"
down_revision: str | Sequence[str] | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP = "roof_app"
COMPANY = "company_id = current_company()"


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE exports (
          id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          company_id   uuid NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
          requested_by uuid REFERENCES users(id) ON DELETE SET NULL,
          status       text NOT NULL DEFAULT 'queued'
                       CHECK (status IN ('queued', 'running', 'ready', 'failed')),
          attempts     int NOT NULL DEFAULT 0,
          run_after    timestamptz NOT NULL DEFAULT now(),
          size_bytes   bigint CHECK (size_bytes > 0),
          expires_at   timestamptz,
          created_at   timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    # One at a time for each company.
    op.execute(
        "CREATE UNIQUE INDEX exports_one_running ON exports (company_id)"
        " WHERE status IN ('queued', 'running')"
    )
    op.execute("ALTER TABLE exports ENABLE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY same_company ON exports USING ({COMPANY}) WITH CHECK ({COMPANY})")
    op.execute(
        "CREATE POLICY own_of_customer ON exports AS RESTRICTIVE"
        " USING (current_customer() IS NULL) WITH CHECK (current_customer() IS NULL)"
    )
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON exports TO {APP}")

    # Written together with what is erased, so no file is forgotten. Closed to the app login.
    op.execute(
        """
        CREATE TABLE file_deletions (
          storage_key text PRIMARY KEY,
          run_after   timestamptz NOT NULL DEFAULT now(),
          created_at  timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("ALTER TABLE file_deletions ENABLE ROW LEVEL SECURITY")

    op.execute(
        "ALTER TABLE emails ADD COLUMN company_id uuid REFERENCES companies(id) ON DELETE CASCADE"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE emails DROP COLUMN company_id")
    op.execute("DROP TABLE file_deletions")
    op.execute("DROP TABLE exports")
