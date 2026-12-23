"""A local turn waits and carries on (ADR 0040): why and since when it waits, when it goes on, how long it has
worked, how often a plan's limit stopped it, and the model its requester chose instead.

Every column is nullable or has a default, so a server still on the old version keeps writing turns.

Revision ID: c91f4e2ab7d0
Revises: 9b4e7d2c6a18
Create Date: 2026-12-23 10:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "c91f4e2ab7d0"
down_revision: str | Sequence[str] | None = "9b4e7d2c6a18"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")
NEW = (
    "can_resume",
    "attempts",
    "cut_offs",
    "limits_used",
    "worked_seconds",
    "waiting_reason",
    "waiting_since",
    "resume_at",
    "resets_at",
    "taken_at",
    "full_prompt",
    "switched_to",
    "waited",
    "reminded",
)


def upgrade() -> None:
    zero = sa.text("0")
    op.add_column("local_turns", sa.Column("can_resume", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("local_turns", sa.Column("attempts", sa.Integer(), nullable=False, server_default=zero))
    op.add_column("local_turns", sa.Column("cut_offs", sa.Integer(), nullable=False, server_default=zero))
    op.add_column("local_turns", sa.Column("limits_used", sa.Integer(), nullable=False, server_default=zero))
    op.add_column("local_turns", sa.Column("worked_seconds", sa.Integer(), nullable=False, server_default=zero))
    op.add_column("local_turns", sa.Column("waiting_reason", sa.String(length=20), nullable=True))
    op.add_column("local_turns", sa.Column("waiting_since", sa.DateTime(timezone=True), nullable=True))
    op.add_column("local_turns", sa.Column("resume_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("local_turns", sa.Column("resets_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("local_turns", sa.Column("taken_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("local_turns", sa.Column("full_prompt", sa.Text(), nullable=True))
    op.add_column("local_turns", sa.Column("switched_to", sa.String(length=200), nullable=True))
    op.add_column("local_turns", sa.Column("waited", JSON, nullable=True))
    op.add_column("local_turns", sa.Column("reminded", JSON, nullable=True))


def downgrade() -> None:
    """A turn that waits can't be told apart from an ended one by the old version, and one back in the queue it
    would start from the beginning, though its agent had begun: those are cancelled, with the runs that wait for
    them."""
    op.execute(
        "UPDATE runs SET status = 'cancelled', finished_at = CURRENT_TIMESTAMP WHERE status = 'waiting_desktop' AND id "
        "IN (SELECT run_id FROM local_turns WHERE state IN ('waiting_limit', 'interrupted', 'parked') "
        "OR (state = 'queued' AND attempts > 0))"
    )
    op.execute(
        "UPDATE local_turns SET state = 'cancelled', finished_at = CURRENT_TIMESTAMP "
        "WHERE state IN ('waiting_limit', 'interrupted', 'parked') OR (state = 'queued' AND attempts > 0)"
    )
    for name in reversed(NEW):
        op.drop_column("local_turns", name)
