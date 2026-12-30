"""API-26: what was wrong at the last check of a website, so its owner can fix it.

Revision ID: 0018
Revises: 0017
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0018"
down_revision: str | Sequence[str] | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE websites ADD COLUMN problem text NOT NULL DEFAULT ''")


def downgrade() -> None:
    op.execute("ALTER TABLE websites DROP COLUMN problem")
