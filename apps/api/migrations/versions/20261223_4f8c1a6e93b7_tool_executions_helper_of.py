"""Helpers (ADR 0047): `tool_executions.helper_of`, the `web.helpers` call whose helper made this one, so what a
helper looked up is kept with the run without being shown as a line of the bot's own. Only an empty column:
the version running meanwhile isn't affected.

Revision ID: 4f8c1a6e93b7
Revises: c91f4e2ab7d0
Create Date: 2026-12-23 09:50:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "4f8c1a6e93b7"
down_revision: str | Sequence[str] | None = "c91f4e2ab7d0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tool_executions", sa.Column("helper_of", sa.Uuid(), nullable=True))


def downgrade() -> None:
    op.drop_column("tool_executions", "helper_of")
