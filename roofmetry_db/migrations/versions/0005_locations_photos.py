"""DB-6: address, building and several photos to choose from.

Revision ID: 0005
Revises: 0004
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: str | Sequence[str] | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSONB = postgresql.JSONB()
FLOAT = postgresql.DOUBLE_PRECISION()


def upgrade() -> None:
    op.create_table(
        "locations",
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("lon", FLOAT, nullable=False),
        sa.Column("lat", FLOAT, nullable=False),
        sa.Column("match", sa.Text(), nullable=False),
        sa.Column("geocoder", sa.Text(), nullable=False),
        sa.Column("building_id", sa.Text(), nullable=True),
        sa.Column("building", JSONB, nullable=True),
        sa.Column("building_source", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("heights", JSONB, server_default=sa.text("'{}'"), nullable=False),
        sa.Column("draft", JSONB, nullable=True),
        sa.Column("prep_status", sa.Text(), server_default=sa.text("'queued'"), nullable=False),
        sa.Column("prep_step", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("prep_error", sa.Text(), nullable=True),
        sa.Column("prep_attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "prep_changed_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("project_id", name="locations_pkey"),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], ondelete="CASCADE", name="locations_project_id_fkey"
        ),
        sa.CheckConstraint("lon BETWEEN -180 AND 180", name="locations_lon_check"),
        sa.CheckConstraint("lat BETWEEN -85 AND 85", name="locations_lat_check"),
        sa.CheckConstraint("match IN ('exact', 'approximate')", name="locations_match_check"),
        sa.CheckConstraint(
            "prep_status IN ('queued', 'running', 'ready', 'failed')",
            name="locations_prep_status_check",
        ),
    )
    op.create_index(
        "locations_waiting",
        "locations",
        ["prep_changed_at"],
        postgresql_where=sa.text("prep_status IN ('queued', 'running')"),
    )

    # Several photos per project; exactly one is selected.
    op.drop_constraint("images_project_id_key", "images", type_="unique")
    op.add_column(
        "images", sa.Column("origin", sa.Text(), server_default=sa.text("'upload'"), nullable=False)
    )
    op.add_column(
        "images",
        sa.Column("selected", sa.Boolean(), server_default=sa.text("true"), nullable=False),
    )
    op.add_column("images", sa.Column("m_per_px", FLOAT, nullable=True))
    op.add_column("images", sa.Column("source_m_per_px", FLOAT, nullable=True))
    op.add_column("images", sa.Column("provider", sa.Text(), nullable=True))
    op.add_column("images", sa.Column("attribution", sa.Text(), nullable=True))
    op.add_column("images", sa.Column("captured_from", sa.Date(), nullable=True))
    op.add_column("images", sa.Column("captured_to", sa.Date(), nullable=True))
    op.add_column(
        "images", sa.Column("rating", JSONB, server_default=sa.text("'{}'"), nullable=False)
    )
    op.create_check_constraint("images_origin_check", "images", "origin IN ('upload', 'address')")
    op.create_check_constraint("images_m_per_px_check", "images", "m_per_px > 0")
    op.create_check_constraint("images_source_m_per_px_check", "images", "source_m_per_px > 0")
    op.create_check_constraint("images_dates", "images", "captured_to >= captured_from")
    op.create_check_constraint(
        "images_address_facts",
        "images",
        "origin = 'upload' OR (source_kind = 'photo' AND m_per_px IS NOT NULL"
        " AND source_m_per_px IS NOT NULL AND provider IS NOT NULL AND attribution IS NOT NULL)",
    )
    op.create_index(
        "images_one_selected",
        "images",
        ["project_id"],
        unique=True,
        postgresql_where=sa.text("selected"),
    )
    op.create_index("images_project", "images", ["project_id"])

    # Adding a column with a fixed default does not touch existing rows, so the
    # trigger that keeps measurements final does not fire.
    op.add_column(
        "measurements",
        sa.Column("source", JSONB, server_default=sa.text("'{}'"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("measurements", "source")

    # The old one-image rule can only return once the other photos are gone.
    op.execute("DELETE FROM images WHERE NOT selected")
    op.drop_index("images_project", table_name="images")
    op.drop_index("images_one_selected", table_name="images")
    for name in (
        "images_address_facts",
        "images_dates",
        "images_source_m_per_px_check",
        "images_m_per_px_check",
        "images_origin_check",
    ):
        op.drop_constraint(name, "images", type_="check")
    for column in (
        "rating",
        "captured_to",
        "captured_from",
        "attribution",
        "provider",
        "source_m_per_px",
        "m_per_px",
        "selected",
        "origin",
    ):
        op.drop_column("images", column)
    op.create_unique_constraint("images_project_id_key", "images", ["project_id"])

    op.drop_index("locations_waiting", table_name="locations")
    op.drop_table("locations")
