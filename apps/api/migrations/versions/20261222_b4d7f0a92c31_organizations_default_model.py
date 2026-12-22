"""`organizations.default_model_id` (ADR 0042): the model its bots use when they have none of their own.
Null: BotDesk picks one from the providers that are connected. Safe while the old version runs: it
doesn't know the column, and it's nullable.

Revision ID: b4d7f0a92c31
Revises: 7c3e9a1f5d20
Create Date: 2026-12-22 16:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b4d7f0a92c31"
down_revision: str | Sequence[str] | None = "7c3e9a1f5d20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("organizations", sa.Column("default_model_id", sa.String(length=200), nullable=True))


def downgrade() -> None:
    op.drop_column("organizations", "default_model_id")
