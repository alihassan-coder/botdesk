"""A local turn remembers that its agent has read something on the computer (`local_turns.has_read`,
ADR 0042): from then on it asks before it opens a web address. Turns that already recorded a step count
as having read, because a chat's next turn continues their session.

Revision ID: e6b0c4d92f17
Revises: 7c3e9a1f5d20
Create Date: 2026-12-22 16:20:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e6b0c4d92f17"
down_revision: str | Sequence[str] | None = "7c3e9a1f5d20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("local_turns") as batch_op:
        batch_op.add_column(sa.Column("has_read", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.execute("UPDATE local_turns SET has_read = true WHERE steps > 0")


def downgrade() -> None:
    with op.batch_alter_table("local_turns") as batch_op:
        batch_op.drop_column("has_read")
