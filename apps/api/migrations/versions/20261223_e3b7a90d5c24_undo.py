"""Undo (ADR 0051): who undid a tool call, when and what came of it, and what files held before a bot replaced
them. Only empty columns and a new table: the version running meanwhile isn't affected.

Revision ID: e3b7a90d5c24
Revises: a52e7c4d18f6
Create Date: 2026-12-23 12:30:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e3b7a90d5c24"
down_revision: str | Sequence[str] | None = "a52e7c4d18f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SAID = "ix_tool_executions_undo_message_id"


def _belongs_to(column: str, other: str, ondelete: str) -> sa.ForeignKeyConstraint:
    name = f"fk_file_versions_{column}_{other}"
    return sa.ForeignKeyConstraint([column], [f"{other}.id"], name=name, ondelete=ondelete)


def upgrade() -> None:
    # The new table points at tables that are always in use, and `tool_executions` gets columns: each needs a
    # moment alone with them. Behind a long query it gives up, instead of making everybody wait; run it again.
    # `tool_executions` first, `runs` after: a run that saves a tool's answer takes them in that order too.
    if op.get_context().dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column("tool_executions", sa.Column("undo_state", sa.String(length=10), nullable=True))
    op.add_column("tool_executions", sa.Column("undo_detail", sa.Text(), nullable=True))
    op.add_column("tool_executions", sa.Column("undo_by", sa.Uuid(), nullable=True))
    op.add_column("tool_executions", sa.Column("undo_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("tool_executions", sa.Column("undo_message_id", sa.Uuid(), nullable=True))
    said = sa.text("undo_message_id IS NOT NULL")
    op.create_index(SAID, "tool_executions", ["undo_message_id"], postgresql_where=said, sqlite_where=said)

    op.create_table(
        "file_versions",
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("bot_id", sa.Uuid(), nullable=True),
        sa.Column("path", sa.String(length=300), nullable=False),
        sa.Column("file_id", sa.Uuid(), nullable=False),
        sa.Column("storage_key", sa.String(length=600), nullable=False),
        sa.Column("storage", sa.String(length=400), nullable=False),
        sa.Column("content_type", sa.String(length=120), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=True),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("spare", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        _belongs_to("org_id", "organizations", "CASCADE"),
        _belongs_to("bot_id", "bots", "CASCADE"),
        _belongs_to("run_id", "runs", "SET NULL"),
        _belongs_to("user_id", "users", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_file_versions"),
    )
    op.create_index("ix_file_versions_org_id_bot_id_path", "file_versions", ["org_id", "bot_id", "path"])
    op.create_index("ix_file_versions_created_at", "file_versions", ["created_at"])


def downgrade() -> None:
    op.drop_index(SAID, table_name="tool_executions")
    with op.batch_alter_table("tool_executions") as executions:
        for column in ("undo_message_id", "undo_at", "undo_by", "undo_detail", "undo_state"):
            executions.drop_column(column)
    # The kept bytes in BotDesk's own database go too: nothing else points at them.
    op.execute("DELETE FROM file_blobs WHERE storage_key LIKE 'botdesk/\\_replaced/%' ESCAPE '\\'")
    op.drop_table("file_versions")
