"""The "While you were away" report: how far each member has seen it, and their daily email.

Only nullable columns, so the version still running while this is applied isn't affected. The index its query
needs is the next migration's.

Revision ID: a4e8c2f6d1b9
Revises: 4b8a1d6e2f93
Create Date: 2026-12-22 14:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a4e8c2f6d1b9"
down_revision: str | Sequence[str] | None = "4b8a1d6e2f93"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MOMENTS = ("last_seen_at", "previously_seen_at", "put_away_at", "daily_email_handled_at", "daily_email_covered_until")


def upgrade() -> None:
    for column in MOMENTS:
        op.add_column("memberships", sa.Column(column, sa.DateTime(timezone=True), nullable=True))
    op.add_column("memberships", sa.Column("daily_email_minute", sa.Integer(), nullable=True))
    op.add_column("memberships", sa.Column("daily_email_address", sa.String(length=320), nullable=True))


def downgrade() -> None:
    op.drop_column("memberships", "daily_email_address")
    op.drop_column("memberships", "daily_email_minute")
    for column in reversed(MOMENTS):
        op.drop_column("memberships", column)
