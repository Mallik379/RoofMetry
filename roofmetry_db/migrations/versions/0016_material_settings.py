"""API-17: material settings of a company.

Holds only what the company changed; the usual values are in app/materials.py.

Revision ID: 0016
Revises: 0015
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0016"
down_revision: str | Sequence[str] | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE companies ADD COLUMN materials jsonb NOT NULL DEFAULT '{}'")
    op.execute("GRANT UPDATE (materials) ON companies TO roof_app")


def downgrade() -> None:
    op.execute("ALTER TABLE companies DROP COLUMN materials")
