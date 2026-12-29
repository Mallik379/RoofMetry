"""DB-4: confirmed measurements (history). Rows can be added, never changed.

Revision ID: 0004
Revises: 0003
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | Sequence[str] | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "measurements",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("engine_version", sa.Text(), nullable=False),
        sa.Column("outline", postgresql.JSONB(), nullable=False),
        sa.Column("result", postgresql.JSONB(), nullable=False),
        sa.Column("plan_area_m2", postgresql.DOUBLE_PRECISION(), nullable=False),
        sa.Column("area_m2", postgresql.DOUBLE_PRECISION(), nullable=False),
        sa.Column("estimated_share", postgresql.DOUBLE_PRECISION(), nullable=False),
        sa.Column(
            "created_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="measurements_pkey"),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            ondelete="CASCADE",
            name="measurements_project_id_fkey",
        ),
        sa.UniqueConstraint("project_id", "version", name="measurements_project_id_version_key"),
        sa.CheckConstraint("version >= 1", name="measurements_version_check"),
        sa.CheckConstraint("plan_area_m2 > 0", name="measurements_plan_area_m2_check"),
        sa.CheckConstraint(
            "estimated_share BETWEEN 0 AND 1", name="measurements_estimated_share_check"
        ),
        sa.CheckConstraint("area_m2 >= plan_area_m2 - 0.000001", name="measurements_check"),
    )
    op.execute(
        """
        CREATE FUNCTION measurements_are_final() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          RAISE EXCEPTION 'confirmed measurements cannot be changed';
        END $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER measurements_no_update BEFORE UPDATE ON measurements
          FOR EACH ROW EXECUTE FUNCTION measurements_are_final();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER measurements_no_update ON measurements")
    op.execute("DROP FUNCTION measurements_are_final()")
    op.drop_table("measurements")
