"""API-8: which outline revision a measurement confirmed.

Confirming the same revision twice must return the first row, also when two
requests arrive at the same moment. The unique rule lets the database enforce it.
Older rows keep an empty value (unique ignores empty values).

Revision ID: 0007
Revises: 0006
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | Sequence[str] | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("measurements", sa.Column("outline_revision", sa.Integer(), nullable=True))
    op.create_check_constraint(
        "measurements_outline_revision_check", "measurements", "outline_revision >= 0"
    )
    op.create_unique_constraint(
        "measurements_project_id_outline_revision_key",
        "measurements",
        ["project_id", "outline_revision"],
    )


def downgrade() -> None:
    op.drop_constraint("measurements_project_id_outline_revision_key", "measurements")
    op.drop_constraint("measurements_outline_revision_check", "measurements")
    op.drop_column("measurements", "outline_revision")
