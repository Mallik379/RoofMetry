"""DB-5: accounts (users and login sessions).

Revision ID: 0006
Revises: 0005
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | Sequence[str] | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUID = postgresql.UUID(as_uuid=True)
TIMESTAMPTZ = postgresql.TIMESTAMP(timezone=True)

# Before DB-5: no change at all.
FINAL_ALWAYS = """
CREATE OR REPLACE FUNCTION measurements_are_final() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'confirmed measurements cannot be changed';
END $$;
"""

# From DB-5: deleting a user sets confirmed_by to null (ON DELETE SET NULL), which
# is an UPDATE. Allow exactly that: confirmed_by becomes null and every other
# column stays the same. Comparing the whole rows also covers columns added later.
FINAL_EXCEPT_USER_DELETED = """
CREATE OR REPLACE FUNCTION measurements_are_final() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.confirmed_by IS NOT NULL
     AND NEW.confirmed_by IS NULL
     AND (to_jsonb(NEW) - 'confirmed_by') = (to_jsonb(OLD) - 'confirmed_by') THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION 'confirmed measurements cannot be changed';
END $$;
"""


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", UUID, server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("company_id", UUID, nullable=False),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("created_at", TIMESTAMPTZ, server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name="users_pkey"),
        sa.ForeignKeyConstraint(
            ["company_id"], ["companies.id"], ondelete="CASCADE", name="users_company_id_fkey"
        ),
        sa.CheckConstraint("role IN ('owner', 'staff')", name="users_role_check"),
    )
    op.create_index("users_email", "users", [sa.text("lower(email)")], unique=True)
    op.create_index("users_company", "users", ["company_id"])

    op.create_table(
        "login_sessions",
        sa.Column("token_hash", postgresql.BYTEA(), nullable=False),
        sa.Column("user_id", UUID, nullable=False),
        sa.Column("expires_at", TIMESTAMPTZ, nullable=False),
        sa.PrimaryKeyConstraint("token_hash", name="login_sessions_pkey"),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE", name="login_sessions_user_id_fkey"
        ),
    )
    op.create_index("login_sessions_user", "login_sessions", ["user_id"])

    op.add_column("measurements", sa.Column("confirmed_by", UUID, nullable=True))
    op.create_foreign_key(
        "measurements_confirmed_by_fkey",
        "measurements",
        "users",
        ["confirmed_by"],
        ["id"],
        ondelete="SET NULL",
    )
    op.execute(FINAL_EXCEPT_USER_DELETED)


def downgrade() -> None:
    op.execute(FINAL_ALWAYS)
    op.drop_constraint("measurements_confirmed_by_fkey", "measurements", type_="foreignkey")
    op.drop_column("measurements", "confirmed_by")
    op.drop_index("login_sessions_user", table_name="login_sessions")
    op.drop_table("login_sessions")
    op.drop_index("users_company", table_name="users")
    op.drop_index("users_email", table_name="users")
    op.drop_table("users")
