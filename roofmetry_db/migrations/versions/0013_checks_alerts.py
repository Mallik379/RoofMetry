"""DB-13: health checks, alerts and data keeping.

The SQL is the one in docs/prompts/04-database-more.md.

Revision ID: 0013
Revises: 0012
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0013"
down_revision: str | Sequence[str] | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UP = """
ALTER TABLE companies
  ADD COLUMN retention_days int CHECK (retention_days BETWEEN 30 AND 3650),
  ADD COLUMN closing_at     timestamptz,
  ADD COLUMN closed_at      timestamptz;

CREATE TABLE schedules (
  name     text PRIMARY KEY,
  every    interval NOT NULL,
  next_run timestamptz NOT NULL DEFAULT now(),
  failures int NOT NULL DEFAULT 0,
  enabled  boolean NOT NULL DEFAULT true
);

CREATE TABLE check_runs (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name       text NOT NULL,
  status     text NOT NULL CHECK (status IN ('ok', 'problem', 'failed')),
  output     jsonb NOT NULL,
  ms         int NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX check_runs_name ON check_runs (name, created_at DESC);

CREATE TABLE alerts (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  source     text NOT NULL,
  detail     jsonb NOT NULL,
  opened_at  timestamptz NOT NULL DEFAULT now(),
  last_seen  timestamptz NOT NULL DEFAULT now(),
  closed_at  timestamptz,
  decision   text CHECK (decision IN ('noted', 'approved', 'rejected')),
  decided_by uuid REFERENCES users ON DELETE SET NULL,
  note       text
);
CREATE UNIQUE INDEX alerts_one_open ON alerts (source) WHERE closed_at IS NULL;
"""

DOWN = """
DROP TABLE alerts;
DROP TABLE check_runs;
DROP TABLE schedules;
ALTER TABLE companies DROP COLUMN closed_at, DROP COLUMN closing_at, DROP COLUMN retention_days;
"""


def upgrade() -> None:
    for statement in UP.strip().split(";\n"):
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWN.strip().split(";\n"):
        op.execute(statement)
