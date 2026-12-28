# Prompt 4 of 6: database tables, part 2

For Claude Code. This file continues `01-database.md`. The rules there apply here too. Build **only the module I name**, for example "Build DB-7". Stop after each module, show me what you tested, and commit to git.

Files 1 to 3 build the measuring app. Files 4 to 6 add everything else the old platform could do: team, reports, gutters, fascia, siding, commercial roofs, several buildings, drawings, customer requests, API, billing, partners and the public website. `00-features.md` lists every old feature and the module that covers it.

## Build order, part 2

Finish phases 1 to 3 in `01-database.md` first. Then again: database, backend, UI.

| Order | Modules | What it gives |
|---|---|---|
| **Phase 4: database** | | |
| 33 to 38 | DB-8, DB-9, DB-10, DB-11, DB-12, DB-13 | Tables for reports, products, requests, API, billing and data keeping |
| 39 | DB-7 | Roles and team. Sign-in does not work again until API-15, so build that directly afterwards |
| **Phase 5: backend API** | | |
| 40, 41 | API-15, API-16 | Team, roles, email, password reset, two-step sign-in |
| 42 to 44 | API-17, API-18, API-19 | Branding, PDF report, side photos, values checked on site |
| 45 to 48 | API-20, API-21, API-22, API-23 | Gutters, fascia, siding, commercial roofs, several buildings |
| 49 | API-24 | Reading PDF and DXF drawings |
| 50 to 53 | API-25, API-26, API-27, API-28 | Customer requests, website form, customer accounts |
| 54, 55 | API-29, API-30 | API for other software, webhooks |
| 56 to 59 | API-31, API-32, API-33, API-34 | Credits, payments, partners |
| 60, 61 | API-35, API-36 | Platform page, health checks, export and erasure |
| 62 | API-37 | Optional AI check |
| **Phase 6: UI** | | |
| 63 to 65 | UI-13, UI-14, UI-15 | Left menu, team, your account |
| 66, 67 | UI-16, UI-17 | Branding, report, site checks |
| 68, 69 | UI-18, UI-19 | Gutters, fascia, siding, commercial, several buildings |
| 70 | UI-20 | Drawing reader |
| 71 to 74 | UI-21, UI-22, UI-23, UI-24 | Requests, request page, visitor pages, customer area |
| 75 | UI-25 | API keys and webhooks |
| 76, 77 | UI-26, UI-27 | Billing, partner page |
| 78, 79 | UI-28, UI-29 | Platform page, your data |
| 80, 81 | UI-30, UI-31 | AI check, public website |
| **Phase 7: going live** | | |
| 82 to 84 | DB-14, API-38, API-39 | Protection between companies, Docker, going live |

- Leave out DB-12, API-31 to API-34, UI-26 and UI-27 until you want to charge money. API-28 and the prices work without them.
- **Finish phase 7 before any company other than your own stores data.**

## Rules for part 2

- Every table with customer data has a `company_id`, or belongs to a row that has one.
- Money is a whole number in the smallest unit, such as cents, with a three-letter currency. Never use a decimal number for money.
- Links and keys that open something are stored only as a SHA-256 hash.
- The SQL was run in this order on PostgreSQL 16, starting from a database with data in it: DB-1 to DB-6, then DB-8 to DB-13, then DB-7 and DB-14.

---

## DB-7: People, roles, sign-in and email

A person can now belong to several companies, with a role in each.

```sql
CREATE TABLE memberships (
  company_id uuid NOT NULL REFERENCES companies ON DELETE CASCADE,
  user_id    uuid NOT NULL REFERENCES users ON DELETE CASCADE,
  role       text NOT NULL CHECK (role IN ('owner', 'manager', 'staff', 'customer', 'partner')),
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (company_id, user_id)
);
CREATE INDEX memberships_user ON memberships (user_id);
INSERT INTO memberships (company_id, user_id, role, created_at)
  SELECT company_id, id, role, created_at FROM users;

ALTER TABLE users
  DROP COLUMN company_id,
  DROP COLUMN role,
  ADD COLUMN disabled        boolean NOT NULL DEFAULT false,
  ADD COLUMN platform_role   text CHECK (platform_role IN ('admin', 'super_admin')),
  ADD COLUMN totp_secret     bytea,
  ADD COLUMN totp_on         boolean NOT NULL DEFAULT false,
  ADD COLUMN totp_last_step  bigint NOT NULL DEFAULT 0,
  ADD COLUMN recovery_hashes bytea[] NOT NULL DEFAULT '{}';

DELETE FROM login_sessions;
ALTER TABLE login_sessions
  ADD COLUMN company_id    uuid NOT NULL REFERENCES companies ON DELETE CASCADE,
  ADD COLUMN second_factor boolean NOT NULL DEFAULT false;

CREATE TABLE invites (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  company_id  uuid NOT NULL REFERENCES companies ON DELETE CASCADE,
  email       text NOT NULL,
  role        text NOT NULL CHECK (role IN ('owner', 'manager', 'staff', 'customer')),
  token_hash  bytea NOT NULL UNIQUE,
  expires_at  timestamptz NOT NULL,
  accepted_at timestamptz,
  created_by  uuid REFERENCES users ON DELETE SET NULL,
  created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX invites_company ON invites (company_id, created_at DESC);

CREATE TABLE password_resets (
  token_hash bytea PRIMARY KEY,
  user_id    uuid NOT NULL REFERENCES users ON DELETE CASCADE,
  expires_at timestamptz NOT NULL,
  used_at    timestamptz
);

CREATE TABLE emails (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  to_email   text NOT NULL,
  subject    text NOT NULL,
  body       text NOT NULL,
  status     text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'sent', 'failed')),
  attempts   int  NOT NULL DEFAULT 0,
  run_after  timestamptz NOT NULL DEFAULT now(),
  last_error text,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX emails_queue ON emails (run_after) WHERE status = 'queued';

CREATE TABLE audit_log (
  id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  company_id uuid REFERENCES companies ON DELETE SET NULL,
  actor      text NOT NULL,
  action     text NOT NULL,
  target     text NOT NULL DEFAULT '',
  detail     jsonb NOT NULL DEFAULT '{}',
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX audit_log_company ON audit_log (company_id, created_at DESC);
```

- The migration signs everyone out once, because a session now belongs to one company.
- Encrypt `totp_secret` with a key from the settings. Clear the `body` of an email once it is sent, because it can hold a private link.
- Going down again is refused when a person belongs to more than one company or has a role the old table cannot hold.

**Done when**
- Every user from before the migration keeps their company and role.
- Removing a person from one company keeps them in the other.

---

## DB-8: Branding, reports, side photos and checked values

```sql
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
```

- `checked_values` holds a number somebody measured on site. Rows are only added. The newest one for a key counts, and `measured` keeps what the app had calculated.

**Done when:** a second photo of the same side replaces the first, and a report without a confirmed measurement is impossible.

---

## DB-9: Gutters, fascia, siding, commercial and several buildings

```sql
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
```

- A takeoff is calculated from one confirmed roof. All products of a building therefore use the same borders, and the roof is measured only once.
- In a group each building is an ordinary project. One difficult building does not stop the others.

**Done when:** two buildings with the same label in one group are refused, and deleting a group deletes its buildings.

---

## DB-10: Customer requests, websites and prices

```sql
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
```

- The price of a request is fixed when it is sent. A later price change does not touch it.
- `automatic` marks a measurement that no person confirmed. See API-27.

**Done when:** a domain can be verified by only one company at a time, and a request keeps its price after the price list changes.

---

## DB-11: API keys, webhooks and usage

```sql
CREATE TABLE api_keys (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  company_id   uuid NOT NULL REFERENCES companies ON DELETE CASCADE,
  name         text NOT NULL CHECK (length(name) BETWEEN 1 AND 80),
  prefix       text NOT NULL,
  secret_hash  bytea NOT NULL UNIQUE,
  scopes       text[] NOT NULL CHECK (scopes <@ '{projects:read,projects:write,address:read}'::text[]),
  created_by   uuid REFERENCES users ON DELETE SET NULL,
  created_at   timestamptz NOT NULL DEFAULT now(),
  last_used_at timestamptz,
  revoked_at   timestamptz
);
CREATE INDEX api_keys_company ON api_keys (company_id);

CREATE TABLE api_usage (
  company_id uuid NOT NULL REFERENCES companies ON DELETE CASCADE,
  day        date NOT NULL,
  calls      bigint NOT NULL,
  PRIMARY KEY (company_id, day)
);

CREATE TABLE idempotency_keys (
  company_id   uuid NOT NULL REFERENCES companies ON DELETE CASCADE,
  key          text NOT NULL CHECK (length(key) BETWEEN 1 AND 200),
  request_hash text NOT NULL,
  status_code  int,
  response     jsonb,
  created_at   timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (company_id, key)
);

CREATE TABLE webhook_endpoints (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  company_id uuid NOT NULL REFERENCES companies ON DELETE CASCADE,
  url        text NOT NULL CHECK (url LIKE 'https://%'),
  disabled   boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE webhook_deliveries (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  endpoint_id uuid NOT NULL REFERENCES webhook_endpoints ON DELETE CASCADE,
  event       text NOT NULL,
  payload     jsonb NOT NULL,
  status      text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'sent', 'failed')),
  attempts    int  NOT NULL DEFAULT 0,
  run_after   timestamptz NOT NULL DEFAULT now(),
  last_error  text,
  created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX webhook_deliveries_queue ON webhook_deliveries (run_after) WHERE status = 'queued';
```

**Done when:** the plain key appears nowhere in the database, and an unknown scope is refused.

---

## DB-12: Credits, payments and partners

```sql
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
```

- The balance is the sum of `credit_ledger`. It is never stored in its own column.
- A row in `credit_prices` without a company is the list price. A row with a company is an agreed price for that company.
- `customer` payments go straight to the company's own account. `platform` payments are what companies pay you.
- Payments stay when a company is closed, because the books need them.

**Done when:** the same payment event stored twice is refused, and the same purchase cannot add credits twice.

---

## DB-13: Health checks, alerts and data keeping

```sql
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
```

**Done when:** a second problem from the same source updates the open alert instead of opening another.

---

## DB-14: Protection between companies

Until now the program code keeps companies apart. This module makes PostgreSQL do it as well, so one forgotten check cannot show a company's data to another.

Pattern for every table with a `company_id`:

```sql
CREATE FUNCTION current_company() RETURNS uuid LANGUAGE sql STABLE AS
$$ SELECT nullif(current_setting('app.company_id', true), '')::uuid $$;

ALTER TABLE projects ENABLE ROW LEVEL SECURITY;
CREATE POLICY same_company ON projects
  USING (company_id = current_company())
  WITH CHECK (company_id = current_company());

ALTER TABLE outlines ENABLE ROW LEVEL SECURITY;
CREATE POLICY same_company ON outlines
  USING (EXISTS (SELECT 1 FROM projects p WHERE p.id = project_id));
```

- `outlines` shows the pattern for a table that belongs to a project. The inner query is itself limited to the current company.
- Create two database logins. The owner runs migrations. The app uses a second login that owns nothing and cannot switch the protection off. It gets only the rights it needs: it may add to `measurements`, `checked_values`, `credit_ledger` and `audit_log`, but not change them. The one change allowed there is clearing `confirmed_by` when a user is deleted, which the database does itself.
- Each request sets `app.company_id` for its transaction with `set_config('app.company_id', …, true)`.
- A signed-in customer gets a second, stricter rule: only projects and requests with their own `customer_user_id`.
- The few lookups across companies (sign-in, workers taking the next job, website keys, counts for the platform page) go through `SECURITY DEFINER` functions with a fixed `search_path`. `../roof-platform/backend/migrations/versions/0001_foundation.py` shows how.

**Done when**
- As the app login, a query without a company returns nothing, and a query as company B never returns a row of company A. Test every table that holds customer data, and make the test fail when a new table is added without a rule.
- The app login cannot change a confirmed measurement or a ledger row.
