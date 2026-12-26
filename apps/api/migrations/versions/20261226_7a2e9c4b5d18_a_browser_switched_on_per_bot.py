"""Whether a bot may use websites in a browser on the computer it works on (ADR 0058): off for every bot until
someone switches it on. A column with a default: the version running meanwhile isn't affected.

Revision ID: 7a2e9c4b5d18
Revises: 3f8a6c1d7b42
Create Date: 2026-12-26 09:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7a2e9c4b5d18"
down_revision: str | Sequence[str] | None = "3f8a6c1d7b42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "bots", sa.Column("browser_on_computer", sa.Boolean(), server_default=sa.text("false"), nullable=False)
    )


def downgrade() -> None:
    op.drop_column("bots", "browser_on_computer")
