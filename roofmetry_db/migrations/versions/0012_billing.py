"""DB-12: credits, payments and partners.

The SQL is the one in docs/prompts/04-database-more.md.

Revision ID: 0012
Revises: 0011
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0012"
down_revision: str | Sequence[str] | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UP = """
ALTER TABLE companies
  ADD COLUMN is_partner    boolean NOT NULL DEFAULT false,
  ADD COLUMN partner_id    uuid REFERENCES companies ON DELETE SET NULL,
  ADD COLUMN commission_bp int NOT NULL DEFAULT 0 CHECK (commission_bp BETWEEN 0 AND 10000);

CREATE TABLE credit_prices (
  id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  company_id uuid REFERENCES companies ON DELETE CASCADE,
  product    text NOT NULL CHECK (product IN ('roof', 'commercial', 'gutter', 'fascia', 'siding', 'drawing')),
  credits    int  NOT NULL CHECK (credits >= 0),
  UNIQUE NULLS NOT DISTINCT (company_id, product)
);

CREATE TABLE credit_packs (
  id           text PRIMARY KEY,
  credits      int  NOT NULL CHECK (credits > 0),
  currency     text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
  amount_minor int  NOT NULL CHECK (amount_minor > 0),
  active       boolean NOT NULL DEFAULT false
);

CREATE TABLE plans (
  id            text PRIMARY KEY,
  title         text NOT NULL,
  period        text NOT NULL CHECK (period IN ('month', 'year')),
  credits       int  NOT NULL CHECK (credits > 0),
  currency      text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
  amount_minor  int  NOT NULL CHECK (amount_minor > 0),
  stripe_price  text,
  razorpay_plan text,
  active        boolean NOT NULL DEFAULT false
);

CREATE TABLE credit_ledger (
  id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  company_id uuid NOT NULL REFERENCES companies ON DELETE CASCADE,
  delta      int  NOT NULL CHECK (delta <> 0),
  reason     text NOT NULL CHECK (reason IN ('purchase', 'measurement', 'returned', 'refund', 'grant')),
  ref        text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (company_id, reason, ref)
);

CREATE TABLE subscriptions (
  id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  company_id         uuid NOT NULL REFERENCES companies ON DELETE CASCADE,
  plan_id            text NOT NULL REFERENCES plans,
  provider           text NOT NULL CHECK (provider IN ('stripe', 'razorpay')),
  provider_ref       text,
  status             text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'active', 'past_due', 'ended')),
  ends_at_period_end boolean NOT NULL DEFAULT false,
  period_end         timestamptz,
  created_at         timestamptz NOT NULL DEFAULT now(),
  UNIQUE (provider, provider_ref)
);
CREATE UNIQUE INDEX subscriptions_one_live ON subscriptions (company_id) WHERE status IN ('active', 'past_due');

CREATE SEQUENCE receipt_numbers START 1001;
CREATE TABLE payments (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  company_id      uuid REFERENCES companies ON DELETE SET NULL,
  kind            text NOT NULL CHECK (kind IN ('platform', 'customer')),
  provider        text NOT NULL CHECK (provider IN ('stripe', 'razorpay')),
  provider_ref    text,
  subscription_id uuid REFERENCES subscriptions ON DELETE SET NULL,
  request_id      uuid REFERENCES requests ON DELETE SET NULL,
  project_id      uuid REFERENCES projects ON DELETE SET NULL,
  currency        text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
  amount_minor    int  NOT NULL CHECK (amount_minor > 0),
  credits         int  NOT NULL DEFAULT 0 CHECK (credits >= 0),
  status          text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'paid', 'failed', 'refunded')),
  receipt_no      bigint UNIQUE,
  created_at      timestamptz NOT NULL DEFAULT now(),
  paid_at         timestamptz,
  UNIQUE (provider, provider_ref)
);
CREATE INDEX payments_company ON payments (company_id, created_at DESC);

CREATE TABLE payment_accounts (
  company_id  uuid NOT NULL REFERENCES companies ON DELETE CASCADE,
  provider    text NOT NULL CHECK (provider IN ('stripe', 'razorpay')),
  account_ref text NOT NULL,
  PRIMARY KEY (company_id, provider),
  UNIQUE (provider, account_ref)
);

CREATE TABLE payment_events (
  provider    text NOT NULL,
  event_id    text NOT NULL,
  type        text NOT NULL,
  payload     jsonb NOT NULL,
  outcome     text,
  received_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (provider, event_id)
);

CREATE TABLE commissions (
  payment_id   uuid PRIMARY KEY REFERENCES payments,
  partner_id   uuid NOT NULL REFERENCES companies,
  company_id   uuid REFERENCES companies ON DELETE SET NULL,
  currency     text NOT NULL,
  basis_minor  int  NOT NULL,
  rate_bp      int  NOT NULL,
  amount_minor int  NOT NULL,
  status       text NOT NULL DEFAULT 'due' CHECK (status IN ('due', 'settled', 'reversed', 'owed_back')),
  created_at   timestamptz NOT NULL DEFAULT now()
);
"""

DOWN = """
DROP TABLE commissions;
DROP TABLE payment_events;
DROP TABLE payment_accounts;
DROP TABLE payments;
DROP SEQUENCE receipt_numbers;
DROP TABLE subscriptions;
DROP TABLE credit_ledger;
DROP TABLE plans;
DROP TABLE credit_packs;
DROP TABLE credit_prices;
ALTER TABLE companies DROP COLUMN commission_bp, DROP COLUMN partner_id, DROP COLUMN is_partner;
"""


def upgrade() -> None:
    for statement in UP.strip().split(";\n"):
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWN.strip().split(";\n"):
        op.execute(statement)
