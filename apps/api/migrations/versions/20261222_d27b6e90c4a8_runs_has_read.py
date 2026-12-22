"""runs has read

A run whose task was handed over by a local agent that had read its member's computer (ADR 0042).

Revision ID: d27b6e90c4a8
Revises: a4d81c6be073
Create Date: 2026-12-22 12:00:00.000000+00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d27b6e90c4a8"
down_revision: str | Sequence[str] | None = "a4d81c6be073"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # A default the database keeps: a server still on the old version goes on making runs.
    with op.batch_alter_table("runs") as batch_op:
        batch_op.add_column(sa.Column("has_read", sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    with op.batch_alter_table("runs") as batch_op:
        batch_op.drop_column("has_read")
