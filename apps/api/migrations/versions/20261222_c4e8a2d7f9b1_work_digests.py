"""`messages.work`: a bot's reply keeps a short digest of what its tools did and found, for the bot's next
runs in the chat. Nullable: people's messages, replies without tools and older replies have none.

Revision ID: c4e8a2d7f9b1
Revises: b1d6f3a8c2e4
Create Date: 2026-12-22 16:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "c4e8a2d7f9b1"
down_revision: str | Sequence[str] | None = "b1d6f3a8c2e4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    json = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")
    op.add_column("messages", sa.Column("work", json, nullable=True))


def downgrade() -> None:
    op.drop_column("messages", "work")
