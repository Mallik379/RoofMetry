"""API-37: second looks at the borders by an AI service.

Revision ID: 0020
Revises: 0019
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0020"
down_revision: str | Sequence[str] | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP = "roof_app"
PROJECT = "EXISTS (SELECT 1 FROM projects p WHERE p.id = project_id)"


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE ai_checks (
          id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          project_id     uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
          revision       int NOT NULL,
          service        text NOT NULL CHECK (service IN ('claude', 'openai', 'gemini')),
          model          text NOT NULL,
          status         text NOT NULL DEFAULT 'asking'
                         CHECK (status IN ('asking', 'answered', 'thrown_away', 'failed')),
          answer         jsonb,
          decisions      jsonb NOT NULL DEFAULT '{}',
          input_tokens   int CHECK (input_tokens >= 0),
          output_tokens  int CHECK (output_tokens >= 0),
          cost_micro_usd bigint CHECK (cost_micro_usd >= 0),
          asked_by       uuid REFERENCES users(id) ON DELETE SET NULL,
          created_at     timestamptz NOT NULL DEFAULT now(),
          CONSTRAINT ai_checks_answer_check CHECK ((status = 'answered') = (answer IS NOT NULL))
        )
        """
    )
    op.execute("COMMENT ON COLUMN ai_checks.cost_micro_usd IS 'Millionths of a US dollar'")
    op.execute("CREATE INDEX ai_checks_project ON ai_checks (project_id, created_at DESC)")
    op.execute("ALTER TABLE ai_checks ENABLE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY same_company ON ai_checks USING ({PROJECT}) WITH CHECK ({PROJECT})")
    op.execute(
        "CREATE POLICY own_of_customer ON ai_checks AS RESTRICTIVE"
        " USING (current_customer() IS NULL) WITH CHECK (current_customer() IS NULL)"
    )
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ai_checks TO {APP}")


def downgrade() -> None:
    op.execute("DROP TABLE ai_checks")
