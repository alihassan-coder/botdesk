"""Feedback on bots' replies is gone (removed at the owner's request): drop `message_feedback`, with its
indexes and constraints. Down again, the table comes back empty, as f2b5d8e1c7a9 made it.

Revision ID: 2d5a22ea81a3
Revises: bd53a45a5b45
Create Date: 2026-12-08 12:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "2d5a22ea81a3"
down_revision: str | Sequence[str] | None = "bd53a45a5b45"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_index("ix_message_feedback_thread_id", table_name="message_feedback")
    op.drop_index("ix_message_feedback_bot_id_updated_at", table_name="message_feedback")
    op.drop_table("message_feedback")


def downgrade() -> None:
    op.create_table(
        "message_feedback",
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("thread_id", sa.Uuid(), nullable=False),
        sa.Column("message_id", sa.Uuid(), nullable=False),
        sa.Column("bot_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("rating", sa.String(length=4), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["bot_id"], ["bots.id"], name="fk_message_feedback_bot_id_bots", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["message_id"], ["messages.id"], name="fk_message_feedback_message_id_messages", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name="fk_message_feedback_org_id_organizations", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["thread_id"], ["threads.id"], name="fk_message_feedback_thread_id_threads", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_message_feedback_user_id_users", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_message_feedback"),
        sa.UniqueConstraint("message_id", "user_id", name="uq_message_feedback_message_id_user_id"),
    )
    op.create_index("ix_message_feedback_bot_id_updated_at", "message_feedback", ["bot_id", "updated_at"])
    op.create_index("ix_message_feedback_thread_id", "message_feedback", ["thread_id"])
