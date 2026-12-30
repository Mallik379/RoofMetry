"""DB-7: people, roles, sign-in and email.

The SQL is the one in docs/prompts/04-database-more.md.

Revision ID: 0014
Revises: 0013
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0014"
down_revision: str | Sequence[str] | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UP = """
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
"""

DOWN = """
DO $$ BEGIN IF EXISTS (SELECT 1 FROM users u WHERE (SELECT count(*) FROM memberships m WHERE m.user_id = u.id) <> 1) THEN RAISE EXCEPTION 'cannot go back: a person belongs to several companies, or to none'; END IF; END $$;
DO $$ BEGIN IF EXISTS (SELECT 1 FROM memberships WHERE role NOT IN ('owner', 'staff')) THEN RAISE EXCEPTION 'cannot go back: a person has a role that the old table cannot hold'; END IF; END $$;
DROP TABLE audit_log;
DROP TABLE emails;
DROP TABLE password_resets;
DROP TABLE invites;
DELETE FROM login_sessions;
ALTER TABLE login_sessions DROP COLUMN second_factor, DROP COLUMN company_id;
ALTER TABLE users
  DROP COLUMN recovery_hashes,
  DROP COLUMN totp_last_step,
  DROP COLUMN totp_on,
  DROP COLUMN totp_secret,
  DROP COLUMN platform_role,
  DROP COLUMN disabled,
  ADD COLUMN company_id uuid REFERENCES companies ON DELETE CASCADE,
  ADD COLUMN role text CHECK (role IN ('owner', 'staff'));
UPDATE users SET company_id = m.company_id, role = m.role FROM memberships m WHERE m.user_id = users.id;
ALTER TABLE users ALTER COLUMN company_id SET NOT NULL, ALTER COLUMN role SET NOT NULL;
CREATE INDEX users_company ON users (company_id);
DROP TABLE memberships;
"""


def upgrade() -> None:
    for statement in UP.strip().split(";\n"):
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWN.strip().split(";\n"):
        op.execute(statement)
