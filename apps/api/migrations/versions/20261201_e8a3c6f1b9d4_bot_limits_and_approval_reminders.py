"""A bot's own limits per task (`bots.max_steps`, `bots.max_minutes`), and when an approval's reminder
went (`approvals.reminded_at`).

Revision ID: e8a3c6f1b9d4
Revises: d1f4b7e9a2c5
Create Date: 2026-12-01 18:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e8a3c6f1b9d4"
down_revision: str | Sequence[str] | None = "d1f4b7e9a2c5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("bots", sa.Column("max_steps", sa.Integer(), nullable=True))
    op.add_column("bots", sa.Column("max_minutes", sa.Integer(), nullable=True))
    op.add_column("approvals", sa.Column("reminded_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("approvals", "reminded_at")
    op.drop_column("bots", "max_minutes")
    op.drop_column("bots", "max_steps")
