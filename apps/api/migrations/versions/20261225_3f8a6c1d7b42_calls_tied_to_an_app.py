"""Which address and key a call to an organization's own API was decided for (ADR 0060): with others it isn't done.
An empty column: the version running meanwhile isn't affected.

Revision ID: 3f8a6c1d7b42
Revises: 2c7d9e5a1b68
Create Date: 2026-12-25 19:10:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "3f8a6c1d7b42"
down_revision: str | Sequence[str] | None = "2c7d9e5a1b68"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tool_executions", sa.Column("tied_to", sa.String(length=32), nullable=True))


def downgrade() -> None:
    op.drop_column("tool_executions", "tied_to")
