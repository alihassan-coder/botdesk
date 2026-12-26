"""Lessons (ADR 0062): what a person taught a bot by correcting it. A new table: the version running meanwhile isn't
affected.

Revision ID: 7d2c5e9b1a43
Revises: 3f8a6c1d7b42
Create Date: 2026-12-26 10:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7d2c5e9b1a43"
down_revision: str | Sequence[str] | None = "3f8a6c1d7b42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# column → the table it points at, and what happens to a lesson when that row goes
POINTS_AT = {
    "org_id": ("organizations", "CASCADE"),
    "bot_id": ("bots", "CASCADE"),
    "run_id": ("runs", "SET NULL"),
    "thread_id": ("threads", "SET NULL"),
    "for_user_id": ("users", "CASCADE"),
    "taught_by": ("users", "SET NULL"),
    "replaces_id": ("lessons", "SET NULL"),
    "changed_by": ("users", "SET NULL"),
}


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":  # rather fail and be tried again than hold up every run
        op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        "lessons",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("bot_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=True),
        sa.Column("thread_id", sa.Uuid(), nullable=True),
        sa.Column("signal", sa.String(length=10), nullable=False),
        sa.Column("about", sa.String(length=160), nullable=False),
        sa.Column("said", sa.Text(), nullable=True),
        sa.Column("text", sa.String(length=300), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("for_user_id", sa.Uuid(), nullable=True),
        sa.Column("taught_by", sa.Uuid(), nullable=True),
        sa.Column("replaces_id", sa.Uuid(), nullable=True),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("changed_by", sa.Uuid(), nullable=True),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("slipped_at", sa.DateTime(timezone=True), nullable=True),
        *(
            sa.ForeignKeyConstraint(
                [column], [f"{table}.id"], name=op.f(f"fk_lessons_{column}_{table}"), ondelete=when_it_goes
            )
            for column, (table, when_it_goes) in POINTS_AT.items()
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_lessons")),
        sa.UniqueConstraint("run_id", name=op.f("uq_lessons_run_id")),
    )
    op.create_index("ix_lessons_bot_id_status", "lessons", ["bot_id", "status"])
    for column in ("org_id", "thread_id", "for_user_id", "replaces_id"):
        op.create_index(op.f(f"ix_lessons_{column}"), "lessons", [column])


def downgrade() -> None:
    op.drop_table("lessons")
