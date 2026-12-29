"""DB-9: gutters, fascia, siding, commercial roofs and groups of buildings.

The SQL is the one in docs/prompts/04-database-more.md.

Revision ID: 0009
Revises: 0008
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0009"
down_revision: str | Sequence[str] | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UP = """
CREATE TABLE takeoffs (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  measurement_id uuid NOT NULL REFERENCES measurements ON DELETE CASCADE,
  product        text NOT NULL CHECK (product IN ('gutter', 'fascia', 'siding', 'commercial')),
  options        jsonb NOT NULL DEFAULT '{}',
  result         jsonb NOT NULL,
  updated_at     timestamptz NOT NULL DEFAULT now(),
  UNIQUE (measurement_id, product)
);

CREATE TABLE building_groups (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  company_id    uuid NOT NULL REFERENCES companies ON DELETE CASCADE,
  name          text NOT NULL CHECK (length(name) BETWEEN 1 AND 200),
  address       text NOT NULL DEFAULT '',
  customer_name text NOT NULL DEFAULT '',
  created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX building_groups_company ON building_groups (company_id, created_at DESC);

ALTER TABLE projects
  ADD COLUMN group_id    uuid REFERENCES building_groups ON DELETE CASCADE,
  ADD COLUMN group_label text NOT NULL DEFAULT '' CHECK (length(group_label) <= 80);
CREATE UNIQUE INDEX projects_group_label ON projects (group_id, group_label) WHERE group_id IS NOT NULL;

ALTER TABLE reports
  ALTER COLUMN project_id DROP NOT NULL,
  ALTER COLUMN measurement_id DROP NOT NULL,
  ADD COLUMN group_id uuid REFERENCES building_groups ON DELETE CASCADE,
  ADD CONSTRAINT reports_one_owner CHECK (
    (project_id IS NOT NULL AND measurement_id IS NOT NULL AND group_id IS NULL)
    OR (project_id IS NULL AND measurement_id IS NULL AND group_id IS NOT NULL)),
  ADD CONSTRAINT reports_group_version UNIQUE (group_id, product, version);
"""

DOWN = """
DELETE FROM reports WHERE group_id IS NOT NULL;
ALTER TABLE reports
  DROP CONSTRAINT reports_group_version,
  DROP CONSTRAINT reports_one_owner,
  DROP COLUMN group_id,
  ALTER COLUMN measurement_id SET NOT NULL,
  ALTER COLUMN project_id SET NOT NULL;
ALTER TABLE projects DROP COLUMN group_label, DROP COLUMN group_id;
DROP TABLE building_groups;
DROP TABLE takeoffs;
"""


def upgrade() -> None:
    for statement in UP.strip().split(";\n"):
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWN.strip().split(";\n"):
        op.execute(statement)
