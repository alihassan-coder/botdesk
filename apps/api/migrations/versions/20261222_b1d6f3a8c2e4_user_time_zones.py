"""`users.timezone`: each member's time zone (IANA), as their browser says it, so bots know today's date and
time where the person asking is. Nullable: empty until a browser has said it.

Revision ID: b1d6f3a8c2e4
Revises: 7c3e9a1f5d20
Create Date: 2026-12-22 15:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b1d6f3a8c2e4"
down_revision: str | Sequence[str] | None = "7c3e9a1f5d20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("timezone", sa.String(length=64), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "timezone")
