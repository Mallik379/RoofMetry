"""DB-10: customer requests, websites and prices.

The SQL is the one in docs/prompts/04-database-more.md.

Revision ID: 0010
Revises: 0009
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0010"
down_revision: str | Sequence[str] | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UP = """
ALTER TABLE companies
  ADD COLUMN notify_email     text NOT NULL DEFAULT '',
  ADD COLUMN customer_reports boolean NOT NULL DEFAULT false,
  ADD COLUMN customer_payment boolean NOT NULL DEFAULT false,
  ADD COLUMN auto_confirm     boolean NOT NULL DEFAULT false;

ALTER TABLE measurements ADD COLUMN automatic boolean NOT NULL DEFAULT false;
ALTER TABLE projects ADD COLUMN customer_user_id uuid REFERENCES users ON DELETE SET NULL;
CREATE INDEX projects_customer ON projects (customer_user_id) WHERE customer_user_id IS NOT NULL;

CREATE TABLE customer_prices (
  company_id   uuid NOT NULL REFERENCES companies ON DELETE CASCADE,
  product      text NOT NULL CHECK (product IN ('roof', 'commercial', 'gutter', 'fascia', 'siding', 'drawing')),
  currency     text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
  amount_minor int  NOT NULL CHECK (amount_minor > 0),
  PRIMARY KEY (company_id, product)
);

CREATE TABLE websites (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  company_id    uuid NOT NULL REFERENCES companies ON DELETE CASCADE,
  kind          text NOT NULL CHECK (kind IN ('site', 'page')),
  domain        text CHECK (domain = lower(domain)),
  slug          text UNIQUE CHECK (slug ~ '^[a-z0-9][a-z0-9-]{2,59}$'),
  public_key    text NOT NULL UNIQUE,
  verify_token  text NOT NULL,
  verified_at   timestamptz,
  checked_at    timestamptz,
  failed_checks int NOT NULL DEFAULT 0,
  products      text[] NOT NULL DEFAULT '{roof}',
  auto_prepare  boolean NOT NULL DEFAULT false,
  disabled      boolean NOT NULL DEFAULT false,
  created_at    timestamptz NOT NULL DEFAULT now(),
  CHECK ((kind = 'site') = (domain IS NOT NULL) AND (kind = 'page') = (slug IS NOT NULL)),
  UNIQUE (company_id, domain)
);
CREATE UNIQUE INDEX websites_one_owner ON websites (domain) WHERE verified_at IS NOT NULL AND NOT disabled;

CREATE TABLE requests (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  company_id       uuid NOT NULL REFERENCES companies ON DELETE CASCADE,
  website_id       uuid REFERENCES websites ON DELETE SET NULL,
  customer_user_id uuid REFERENCES users ON DELETE SET NULL,
  products         text[] NOT NULL CHECK (cardinality(products) >= 1),
  address          text NOT NULL,
  lon              double precision CHECK (lon BETWEEN -180 AND 180),
  lat              double precision CHECK (lat BETWEEN -85 AND 85),
  building         jsonb,
  building_id      text,
  upload_key       text,
  upload_name      text,
  note             text NOT NULL DEFAULT '' CHECK (length(note) <= 1000),
  contact_name     text NOT NULL,
  contact_email    text NOT NULL,
  contact_phone    text NOT NULL DEFAULT '',
  consent_at       timestamptz NOT NULL,
  currency         text,
  amount_minor     int CHECK (amount_minor > 0),
  paid_at          timestamptz,
  project_id       uuid REFERENCES projects ON DELETE SET NULL,
  erased_at        timestamptz,
  created_at       timestamptz NOT NULL DEFAULT now(),
  CHECK ((currency IS NULL) = (amount_minor IS NULL))
);
CREATE INDEX requests_company ON requests (company_id, created_at DESC);
CREATE INDEX requests_project ON requests (project_id) WHERE project_id IS NOT NULL;
"""

DOWN = """
DROP TABLE requests;
DROP TABLE websites;
DROP TABLE customer_prices;
ALTER TABLE projects DROP COLUMN customer_user_id;
ALTER TABLE measurements DROP COLUMN automatic;
ALTER TABLE companies
  DROP COLUMN auto_confirm,
  DROP COLUMN customer_payment,
  DROP COLUMN customer_reports,
  DROP COLUMN notify_email;
"""


def upgrade() -> None:
    for statement in UP.strip().split(";\n"):
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWN.strip().split(";\n"):
        op.execute(statement)
