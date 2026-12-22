"""Bots prove their work (ADR 0041 §1 and §2): what confirming a tool call found
(`tool_executions.confirmation`), a run's receipt (`runs.receipt`), the second opinion on an approval
(`approvals.second_opinion`), the bot's switch for having its work checked (`bots.checks_enabled`), and
which other companies' models may read the organization's work to check it (`organizations.checker_companies`,
empty until an owner or admin has answered).

Revision ID: 5a9d2e7c4b18
Revises: c4e8b1d7f36a
Create Date: 2026-12-22 14:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "5a9d2e7c4b18"
down_revision: str | Sequence[str] | None = "c4e8b1d7f36a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    op.add_column("tool_executions", sa.Column("confirmation", JSON, nullable=True))
    op.add_column("runs", sa.Column("receipt", JSON, nullable=True))
    op.add_column("approvals", sa.Column("second_opinion", JSON, nullable=True))
    op.add_column("bots", sa.Column("checks_enabled", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column("organizations", sa.Column("checker_companies", JSON, nullable=True))


def downgrade() -> None:
    op.drop_column("organizations", "checker_companies")
    op.drop_column("bots", "checks_enabled")
    op.drop_column("approvals", "second_opinion")
    op.drop_column("runs", "receipt")
    op.drop_column("tool_executions", "confirmation")
