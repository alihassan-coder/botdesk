"""Earned trust (ADR 0041 §3): `promotions`, what bots asked to do by themselves and what people
answered or took back, and `approvals.note`, what a person said was wrong when they denied one.
Only a new table and an empty column: the version running meanwhile isn't affected.

Revision ID: 9b4e7d2c6a18
Revises: 5a9d2e7c4b18
Create Date: 2026-12-22 12:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "9b4e7d2c6a18"
down_revision: str | Sequence[str] | None = "5a9d2e7c4b18"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "promotions"
POINTS_AT = (
    ("org_id", "organizations", "CASCADE"),
    ("bot_id", "bots", "CASCADE"),
    ("connection_id", "connections", "CASCADE"),
    ("approved_by", "users", "SET NULL"),
    ("approval_id", "approvals", "SET NULL"),
    ("tool_execution_id", "tool_executions", "SET NULL"),
    ("thread_id", "threads", "SET NULL"),
    ("rule_id", "approval_rules", "SET NULL"),
    ("settled_by", "users", "SET NULL"),
)


def upgrade() -> None:
    op.add_column("approvals", sa.Column("note", sa.Text(), nullable=True))
    op.create_table(
        TABLE,
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("bot_id", sa.Uuid(), nullable=False),
        sa.Column("tool_name", sa.String(length=120), nullable=False),
        sa.Column("command_prefix", sa.String(length=200), nullable=True),
        sa.Column("connection_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("approvals", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("approved_by", sa.Uuid(), nullable=True),
        sa.Column("approval_id", sa.Uuid(), nullable=True),
        sa.Column("tool_execution_id", sa.Uuid(), nullable=True),
        sa.Column("thread_id", sa.Uuid(), nullable=True),
        sa.Column("reason", sa.String(length=20), nullable=True),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("rule_id", sa.Uuid(), nullable=True),
        sa.Column("settled_by", sa.Uuid(), nullable=True),
        sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        *(
            sa.ForeignKeyConstraint([column], [f"{other}.id"], name=f"fk_{TABLE}_{column}_{other}", ondelete=ondelete)
            for column, other, ondelete in POINTS_AT
        ),
        sa.PrimaryKeyConstraint("id", name=f"pk_{TABLE}"),
    )
    op.create_index(op.f("ix_promotions_bot_id"), TABLE, ["bot_id"], unique=False)
    op.create_index(op.f("ix_promotions_approval_id"), TABLE, ["approval_id"], unique=False)
    op.create_index(
        "uq_promotions_one_open_per_bot",
        TABLE,
        ["bot_id"],
        unique=True,
        postgresql_where=sa.text("status = 'offered'"),
        sqlite_where=sa.text("status = 'offered'"),
    )


def downgrade() -> None:
    op.drop_table(TABLE)
    with op.batch_alter_table("approvals") as approvals:
        approvals.drop_column("note")
