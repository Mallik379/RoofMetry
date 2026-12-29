"""DB-8: branding, reports, side photos and values checked on site.

The SQL is the one in docs/prompts/04-database-more.md.

Revision ID: 0008
Revises: 0007
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008"
down_revision: str | Sequence[str] | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UP = """
ALTER TABLE companies
  ADD COLUMN brand_colour text NOT NULL DEFAULT '#1b1d1a' CHECK (brand_colour ~ '^#[0-9a-fA-F]{6}$'),
  ADD COLUMN contact      text NOT NULL DEFAULT '' CHECK (length(contact) <= 200),
  ADD COLUMN logo_key     text;

ALTER TABLE projects ADD COLUMN customer_name text NOT NULL DEFAULT '' CHECK (length(customer_name) <= 200);

CREATE TABLE reports (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  project_id     uuid NOT NULL REFERENCES projects ON DELETE CASCADE,
  measurement_id uuid NOT NULL REFERENCES measurements ON DELETE CASCADE,
  product        text NOT NULL CHECK (product IN ('roof', 'gutter', 'fascia', 'siding', 'commercial')),
  version        int  NOT NULL CHECK (version >= 1),
  storage_key    text NOT NULL UNIQUE,
  sha256         text NOT NULL,
  size_bytes     int  NOT NULL CHECK (size_bytes > 0),
  created_at     timestamptz NOT NULL DEFAULT now(),
  UNIQUE (project_id, product, version)
);

CREATE TABLE side_photos (
  project_id  uuid NOT NULL REFERENCES projects ON DELETE CASCADE,
  side        text NOT NULL CHECK (side IN ('north', 'east', 'south', 'west')),
  storage_key text NOT NULL UNIQUE,
  taken_on    date,
  created_at  timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (project_id, side)
);

CREATE TABLE checked_values (
  id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  measurement_id uuid NOT NULL REFERENCES measurements ON DELETE CASCADE,
  key            text NOT NULL,
  measured       double precision,
  value          double precision NOT NULL CHECK (value >= 0),
  unit           text NOT NULL CHECK (unit IN ('m', 'm2', 'pitch12', 'count')),
  note           text NOT NULL CHECK (length(note) BETWEEN 5 AND 500),
  checked_by     uuid REFERENCES users ON DELETE SET NULL,
  created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX checked_values_measurement ON checked_values (measurement_id, key, id DESC);
"""

DOWN = """
DROP TABLE checked_values;
DROP TABLE side_photos;
DROP TABLE reports;
ALTER TABLE projects DROP COLUMN customer_name;
ALTER TABLE companies DROP COLUMN logo_key, DROP COLUMN contact, DROP COLUMN brand_colour;
"""


def upgrade() -> None:
    for statement in UP.strip().split(";\n"):
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWN.strip().split(";\n"):
        op.execute(statement)
