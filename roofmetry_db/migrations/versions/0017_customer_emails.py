"""API-25: emails to customers come from the company, and "it is ready" is sent once.

Revision ID: 0017
Revises: 0016
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0017"
down_revision: str | Sequence[str] | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE emails ADD COLUMN from_name text NOT NULL DEFAULT '',"
        " ADD COLUMN reply_to text NOT NULL DEFAULT ''"
    )
    op.execute("ALTER TABLE requests ADD COLUMN done_told_at timestamptz")


def downgrade() -> None:
    op.execute("ALTER TABLE requests DROP COLUMN done_told_at")
    op.execute("ALTER TABLE emails DROP COLUMN reply_to, DROP COLUMN from_name")
