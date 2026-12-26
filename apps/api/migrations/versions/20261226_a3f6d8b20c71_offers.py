"""Offers (ADR 0065): a bot asks whether to do by itself what a person keeps asking for. A new table: the version
running meanwhile isn't affected.

Revision ID: a3f6d8b20c71
Revises: 7d4a1f9c3e58
Create Date: 2026-12-26 18:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

# revision identifiers, used by Alembic.
revision: str = "a3f6d8b20c71"
down_revision: str | Sequence[str] | None = "7d4a1f9c3e58"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# column → the table it points at, and what happens to an offer when that row goes
POINTS_AT = {
    "org_id": ("organizations", "CASCADE"),
    "user_id": ("users", "CASCADE"),
    "bot_id": ("bots", "CASCADE"),
    "thread_id": ("threads", "SET NULL"),
    "routine_id": ("routines", "SET NULL"),
}


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":  # rather fail and be tried again than hold up every run
        op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        "offers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("bot_id", sa.Uuid(), nullable=False),
        sa.Column("thread_id", sa.Uuid(), nullable=True),
        sa.Column("words", sa.Text(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("asked_at", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=False),
        sa.Column("cron", sa.String(length=120), nullable=False),
        sa.Column("timezone", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("routine_id", sa.Uuid(), nullable=True),
        *(
            sa.ForeignKeyConstraint(
                [column], [f"{table}.id"], name=op.f(f"fk_offers_{column}_{table}"), ondelete=when_it_goes
            )
            for column, (table, when_it_goes) in POINTS_AT.items()
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_offers")),
    )
    op.create_index("ix_offers_user_id_bot_id", "offers", ["user_id", "bot_id"])
    for column in ("org_id", "bot_id", "thread_id", "routine_id"):
        op.create_index(op.f(f"ix_offers_{column}"), "offers", [column])


def downgrade() -> None:
    op.drop_table("offers")
