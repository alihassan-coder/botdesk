"""Approval rules, "Always allow" (ADR 0026): a person's approval given in advance, for one bot's
tool, or for the commands that start with given words, on the account it was saved on.

Revision ID: c7e2a9d4f816
Revises: b4d8f2a6c1e3
Create Date: 2026-12-01 12:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c7e2a9d4f816"
down_revision: str | Sequence[str] | None = "b4d8f2a6c1e3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "approval_rules",
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("bot_id", sa.Uuid(), nullable=False),
        sa.Column("tool_name", sa.String(length=120), nullable=False),
        sa.Column("command_prefix", sa.String(length=200), nullable=True),
        sa.Column("connection_id", sa.Uuid(), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("approval_id", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["approval_id"], ["approvals.id"], name="fk_approval_rules_approval_id_approvals", ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["bot_id"], ["bots.id"], name="fk_approval_rules_bot_id_bots", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["connection_id"],
            ["connections.id"],
            name="fk_approval_rules_connection_id_connections",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name="fk_approval_rules_created_by_users", ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name="fk_approval_rules_org_id_organizations", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_approval_rules"),
    )
    op.create_index(op.f("ix_approval_rules_bot_id"), "approval_rules", ["bot_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_approval_rules_bot_id"), table_name="approval_rules")
    op.drop_table("approval_rules")
