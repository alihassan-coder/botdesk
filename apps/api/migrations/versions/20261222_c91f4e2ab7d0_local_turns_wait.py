"""A local turn waits and carries on (ADR 0040): why and since when it waits, when it goes on, how often it
was taken, the whole chat as a prompt, and the model its requester chose instead.

Every column is nullable or has a default, so a server still on the old version keeps writing turns.

Revision ID: c91f4e2ab7d0
Revises: d27b6e90c4a8
Create Date: 2026-12-22 16:30:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c91f4e2ab7d0"
down_revision: str | Sequence[str] | None = "d27b6e90c4a8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEW = ("attempts", "worked_seconds", "waiting_reason", "waiting_since", "resume_at", "full_prompt", "switched_to")


def upgrade() -> None:
    op.add_column("local_turns", sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")))
    op.add_column("local_turns", sa.Column("worked_seconds", sa.Integer(), nullable=False, server_default=sa.text("0")))
    op.add_column("local_turns", sa.Column("waiting_reason", sa.String(length=20), nullable=True))
    op.add_column("local_turns", sa.Column("waiting_since", sa.DateTime(timezone=True), nullable=True))
    op.add_column("local_turns", sa.Column("resume_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("local_turns", sa.Column("full_prompt", sa.Text(), nullable=True))
    op.add_column("local_turns", sa.Column("switched_to", sa.String(length=200), nullable=True))


def downgrade() -> None:
    # The old version knows neither state: such a turn would stay open for ever.
    op.execute(
        "UPDATE local_turns SET state = 'failed', error = 'It was waiting when BotDesk went back a version.' "
        "WHERE state IN ('waiting_limit', 'interrupted')"
    )
    with op.batch_alter_table("local_turns") as batch_op:
        for column in reversed(NEW):
            batch_op.drop_column(column)
