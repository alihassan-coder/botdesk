"""A worker that is switched on only for work (ADR 0061): whether it's awake.

Revision ID: 7d4a1f9c3e58
Revises: 7d2c5e9b1a43
Create Date: 2026-12-26 12:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7d4a1f9c3e58"
down_revision: str | Sequence[str] | None = "7d2c5e9b1a43"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Safe while the old version runs: only a new table."""
    op.create_table(
        "worker_state",
        sa.Column("id", sa.SmallInteger(), autoincrement=False, nullable=False),
        sa.Column("state", sa.String(length=10), nullable=False),
        sa.Column("since", sa.DateTime(timezone=True), nullable=False),
        sa.Column("waker_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rehearsed_by", sa.String(length=100), nullable=True),
        sa.Column("rehearsal", sa.String(length=200), nullable=True),
        sa.Column("rehearsal_problem", sa.Text(), nullable=True),
        sa.Column("asked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("alarm_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("problem", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_worker_state")),
    )


def downgrade() -> None:
    op.drop_table("worker_state")
