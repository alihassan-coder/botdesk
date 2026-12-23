"""`tool_executions.attempts`: how often a call was started, so one whose worker keeps dying on it isn't made
for ever. Only a column that fills itself in: the version running meanwhile isn't affected.

Revision ID: a52e7c4d18f6
Revises: 7d1e5c9a3b60
Create Date: 2026-12-23 11:45:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a52e7c4d18f6"
down_revision: str | Sequence[str] | None = "7d1e5c9a3b60"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tool_executions", sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False))


def downgrade() -> None:
    op.drop_column("tool_executions", "attempts")
