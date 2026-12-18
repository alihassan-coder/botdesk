"""Local agents (ADR 0033): `desktops` (a member's computer with the desktop app linked, its token kept as a
hash) and `local_turns` (one turn of a run done there), and `approvals.local_turn_id` for a local agent's
permission questions. `runs.error_code` grows to 40 characters for "local_agent_unavailable". Runs may now be
`waiting_desktop` (a string, no database enum). Down again, runs waiting for a desktop are cancelled, and the
approvals of local turns go with the turns.

Revision ID: 7c3e9a1f5d20
Revises: 2d5a22ea81a3
Create Date: 2026-12-18 12:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "7c3e9a1f5d20"
down_revision: str | Sequence[str] | None = "2d5a22ea81a3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    op.create_table(
        "desktops",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=60), nullable=False),
        sa.Column("platform", sa.String(length=20), nullable=False),
        sa.Column("app_version", sa.String(length=40), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("token_hint", sa.String(length=8), nullable=False),
        sa.Column("agents", JSON, server_default=sa.text("'[]'"), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_desktops_user_id_users", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_desktops"),
        sa.UniqueConstraint("token_hash", name="uq_desktops_token_hash"),
    )
    op.create_index("ix_desktops_user_id", "desktops", ["user_id"])

    op.create_table(
        "local_turns",
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("thread_id", sa.Uuid(), nullable=False),
        sa.Column("bot_id", sa.Uuid(), nullable=True),
        sa.Column("desktop_id", sa.Uuid(), nullable=True),
        sa.Column("requester_id", sa.Uuid(), nullable=True),
        sa.Column("agent", sa.String(length=40), nullable=False),
        sa.Column("model", sa.String(length=120), nullable=False),
        sa.Column("state", sa.String(length=20), nullable=False),
        sa.Column("instructions", sa.Text(), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("resume_session_id", sa.String(length=200), nullable=True),
        sa.Column("reply_message_id", sa.Uuid(), nullable=False),
        sa.Column("reply", sa.Text(), nullable=True),
        sa.Column("error", sa.String(length=2000), nullable=True),
        sa.Column("agent_session_id", sa.String(length=200), nullable=True),
        sa.Column("detail", sa.String(length=200), nullable=True),
        sa.Column("steps", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_event_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["bot_id"], ["bots.id"], name="fk_local_turns_bot_id_bots", ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["desktop_id"], ["desktops.id"], name="fk_local_turns_desktop_id_desktops", ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name="fk_local_turns_org_id_organizations", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["requester_id"], ["users.id"], name="fk_local_turns_requester_id_users", ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], name="fk_local_turns_run_id_runs", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["thread_id"], ["threads.id"], name="fk_local_turns_thread_id_threads", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_local_turns"),
        sa.UniqueConstraint("run_id", name="uq_local_turns_run_id"),
    )
    op.create_index("ix_local_turns_org_id", "local_turns", ["org_id"])
    op.create_index("ix_local_turns_thread_id", "local_turns", ["thread_id"])
    op.create_index("ix_local_turns_desktop_id_state_created_at", "local_turns", ["desktop_id", "state", "created_at"])
    op.create_index("ix_local_turns_state_created_at", "local_turns", ["state", "created_at"])

    with op.batch_alter_table("approvals") as batch_op:
        batch_op.add_column(sa.Column("local_turn_id", sa.Uuid(), nullable=True))
        batch_op.create_index("ix_approvals_local_turn_id", ["local_turn_id"])
        batch_op.create_foreign_key(
            "fk_approvals_local_turn_id_local_turns", "local_turns", ["local_turn_id"], ["id"], ondelete="CASCADE"
        )

    with op.batch_alter_table("runs") as batch_op:
        batch_op.alter_column(
            "error_code", existing_type=sa.String(length=20), type_=sa.String(length=40), existing_nullable=True
        )


def downgrade() -> None:
    op.execute("UPDATE runs SET status = 'cancelled', finished_at = CURRENT_TIMESTAMP WHERE status = 'waiting_desktop'")
    op.execute("UPDATE runs SET error_code = NULL WHERE length(error_code) > 20")
    with op.batch_alter_table("runs") as batch_op:
        batch_op.alter_column(
            "error_code", existing_type=sa.String(length=40), type_=sa.String(length=20), existing_nullable=True
        )

    op.execute("DELETE FROM approvals WHERE local_turn_id IS NOT NULL")
    with op.batch_alter_table("approvals") as batch_op:
        batch_op.drop_constraint("fk_approvals_local_turn_id_local_turns", type_="foreignkey")
        batch_op.drop_index("ix_approvals_local_turn_id")
        batch_op.drop_column("local_turn_id")

    op.drop_index("ix_local_turns_state_created_at", table_name="local_turns")
    op.drop_index("ix_local_turns_desktop_id_state_created_at", table_name="local_turns")
    op.drop_index("ix_local_turns_thread_id", table_name="local_turns")
    op.drop_index("ix_local_turns_org_id", table_name="local_turns")
    op.drop_table("local_turns")
    op.drop_index("ix_desktops_user_id", table_name="desktops")
    op.drop_table("desktops")
