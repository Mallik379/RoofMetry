"""DB-1: companies, with one default company.

Revision ID: 0001
Revises:
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "companies",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            postgresql.TIMESTAMP(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint("length(name) BETWEEN 1 AND 120", name="companies_name_check"),
        sa.PrimaryKeyConstraint("id", name="companies_pkey"),
    )
    op.execute(
        "INSERT INTO companies (id, name) "
        "VALUES ('00000000-0000-0000-0000-000000000001', 'My company')"
    )


def downgrade() -> None:
    op.drop_table("companies")
