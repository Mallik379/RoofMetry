"""DB-2: projects and images.

Revision ID: 0002
Revises: 0001
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: str | Sequence[str] | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUID = postgresql.UUID(as_uuid=True)
TIMESTAMPTZ = postgresql.TIMESTAMP(timezone=True)


def upgrade() -> None:
    op.create_table(
        "projects",
        sa.Column("id", UUID, server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("company_id", UUID, nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("address", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("display_units", sa.Text(), server_default=sa.text("'ft'"), nullable=False),
        sa.Column("status", sa.Text(), server_default=sa.text("'draft'"), nullable=False),
        sa.Column("created_at", TIMESTAMPTZ, server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", TIMESTAMPTZ, server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name="projects_pkey"),
        sa.ForeignKeyConstraint(
            ["company_id"], ["companies.id"], ondelete="CASCADE", name="projects_company_id_fkey"
        ),
        sa.CheckConstraint("length(name) BETWEEN 1 AND 200", name="projects_name_check"),
        sa.CheckConstraint("display_units IN ('ft', 'm')", name="projects_display_units_check"),
        sa.CheckConstraint("status IN ('draft', 'confirmed')", name="projects_status_check"),
    )
    op.create_index("projects_company", "projects", ["company_id", sa.text("updated_at DESC")])

    op.create_table(
        "images",
        sa.Column("id", UUID, server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("project_id", UUID, nullable=False),
        sa.Column("source_kind", sa.Text(), nullable=False),
        sa.Column("file_name", sa.Text(), nullable=False),
        sa.Column("storage_key", sa.Text(), nullable=False),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("page", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("page_count", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("width_px", sa.Integer(), nullable=False),
        sa.Column("height_px", sa.Integer(), nullable=False),
        sa.Column("quality", postgresql.JSONB(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("created_at", TIMESTAMPTZ, server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name="images_pkey"),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], ondelete="CASCADE", name="images_project_id_fkey"
        ),
        sa.UniqueConstraint("project_id", name="images_project_id_key"),
        sa.UniqueConstraint("storage_key", name="images_storage_key_key"),
        sa.CheckConstraint("source_kind IN ('drawing', 'photo')", name="images_source_kind_check"),
        sa.CheckConstraint("page >= 1", name="images_page_check"),
        sa.CheckConstraint("page_count >= page", name="images_page_count_check"),
        sa.CheckConstraint("width_px > 0", name="images_width_px_check"),
        sa.CheckConstraint("height_px > 0", name="images_height_px_check"),
    )


def downgrade() -> None:
    op.drop_table("images")
    op.drop_index("projects_company", table_name="projects")
    op.drop_table("projects")
