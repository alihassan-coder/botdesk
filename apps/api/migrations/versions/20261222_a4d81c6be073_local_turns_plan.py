"""`local_turns.plan` (ADR 0036): a local agent's plan as the chat last showed it, for the reply to keep.

Revision ID: a4d81c6be073
Revises: a4e8c2f6d1b9
Create Date: 2026-12-22 12:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "a4d81c6be073"
down_revision: str | Sequence[str] | None = "a4e8c2f6d1b9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    op.add_column("local_turns", sa.Column("plan", JSON, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("local_turns") as batch_op:
        batch_op.drop_column("plan")
