"""Bots that come back by themselves and carry on (ADR 0054): follow-ups, and runs in rounds.

Revision ID: 6b1f4d8e2a57
Revises: 9e4b7f2c6d13
Create Date: 2026-12-25 10:00:00

"""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "6b1f4d8e2a57"
down_revision: str | Sequence[str] | None = "9e4b7f2c6d13"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FOLLOW_UPS = "follow-ups"
RUN_FK = "fk_runs_follow_up_id_follow_ups"


def upgrade() -> None:
    """Safe while the old version runs: a new table, and new columns that are nullable or have a default."""
    if op.get_bind().dialect.name == "postgresql":  # rather fail and be tried again than hold up every run
        op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        "follow_ups",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("thread_id", sa.Uuid(), nullable=False),
        sa.Column("bot_id", sa.Uuid(), nullable=False),
        sa.Column("requester_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("instructions", sa.Text(), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("timezone", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("chain_id", sa.Uuid(), nullable=False),
        sa.Column("until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("most_times", sa.Integer(), nullable=False),
        sa.Column("times", sa.Integer(), nullable=False),
        sa.Column("quiet_times", sa.Integer(), nullable=False),
        sa.Column("came_back_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tainted", sa.Boolean(), nullable=False),
        sa.Column("has_read", sa.Boolean(), nullable=False),
        sa.Column("security_level", sa.String(length=30), nullable=False),
        sa.Column("set_key", sa.String(length=200), nullable=False),
        sa.Column("set_by_run_id", sa.Uuid(), nullable=True),
        sa.Column("asked_in_run_id", sa.Uuid(), nullable=True),
        sa.Column("run_id", sa.Uuid(), nullable=True),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f("fk_follow_ups_org_id_organizations"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["thread_id"], ["threads.id"], name=op.f("fk_follow_ups_thread_id_threads"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["bot_id"], ["bots.id"], name=op.f("fk_follow_ups_bot_id_bots"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["requester_id"], ["users.id"], name=op.f("fk_follow_ups_requester_id_users"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["set_by_run_id"], ["runs.id"], name=op.f("fk_follow_ups_set_by_run_id_runs"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["asked_in_run_id"], ["runs.id"], name=op.f("fk_follow_ups_asked_in_run_id_runs"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], name=op.f("fk_follow_ups_run_id_runs"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_follow_ups")),
        sa.UniqueConstraint("set_key", name=op.f("uq_follow_ups_set_key")),
    )
    op.create_index(op.f("ix_follow_ups_org_id"), "follow_ups", ["org_id"])
    op.create_index("ix_follow_ups_status_due_at", "follow_ups", ["status", "due_at"])
    op.create_index("ix_follow_ups_thread_id_status", "follow_ups", ["thread_id", "status"])
    op.create_index("ix_follow_ups_bot_id_status", "follow_ups", ["bot_id", "status"])
    op.create_index(op.f("ix_follow_ups_chain_id"), "follow_ups", ["chain_id"])
    for column in ("set_by_run_id", "asked_in_run_id", "run_id"):  # deleting a chat's runs looks here
        op.create_index(op.f(f"ix_follow_ups_{column}"), "follow_ups", [column])
    with op.batch_alter_table("runs", schema=None) as batch_op:
        batch_op.add_column(sa.Column("follow_up_id", sa.Uuid(), nullable=True))
        batch_op.add_column(sa.Column("quiet", sa.Boolean(), server_default=sa.false(), nullable=False))
        batch_op.add_column(sa.Column("round", sa.Integer(), server_default=sa.text("1"), nullable=False))
        batch_op.add_column(sa.Column("round_progress", sa.Integer(), server_default=sa.text("0"), nullable=False))
        batch_op.add_column(sa.Column("worked_seconds", sa.Integer(), server_default=sa.text("0"), nullable=False))
        batch_op.create_foreign_key(RUN_FK, "follow_ups", ["follow_up_id"], ["id"], ondelete="SET NULL")
        batch_op.create_index(op.f("ix_runs_follow_up_id"), ["follow_up_id"])
    with op.batch_alter_table("bots", schema=None) as batch_op:
        batch_op.add_column(sa.Column("carries_on", sa.Boolean(), server_default=sa.true(), nullable=False))
    _backfill_bindings()


def _backfill_bindings() -> None:
    """Follow-ups switched on for every bot that has no binding for them (new bots get it from
    `bot_service.create_bot`). A bot's Tools tab can switch them off."""
    connection = op.get_bind()
    bots = sa.table(
        "bots", sa.column("id", sa.Uuid()), sa.column("org_id", sa.Uuid()), sa.column("created_by", sa.Uuid())
    )
    bot_tools = sa.table(
        "bot_tools",
        sa.column("id", sa.Uuid()),
        sa.column("org_id", sa.Uuid()),
        sa.column("bot_id", sa.Uuid()),
        sa.column("plugin_id", sa.String()),
        sa.column("connection_id", sa.Uuid()),
        sa.column("enabled", sa.Boolean()),
        sa.column("created_by", sa.Uuid()),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    has_it = sa.exists().where(bot_tools.c.bot_id == bots.c.id, bot_tools.c.plugin_id == FOLLOW_UPS)
    missing = connection.execute(sa.select(bots.c.id, bots.c.org_id, bots.c.created_by).where(~has_it)).all()
    if not missing:
        return
    now = datetime.now(UTC)
    op.bulk_insert(
        bot_tools,
        [
            {
                "id": uuid.uuid4(),
                "org_id": bot.org_id,
                "bot_id": bot.id,
                "plugin_id": FOLLOW_UPS,
                "connection_id": None,
                "enabled": True,
                "created_by": bot.created_by,
                "created_at": now,
                "updated_at": now,
            }
            for bot in missing
        ],
    )


def downgrade() -> None:
    op.execute(sa.text("DELETE FROM bot_tools WHERE plugin_id = :id").bindparams(id=FOLLOW_UPS))
    with op.batch_alter_table("bots", schema=None) as batch_op:
        batch_op.drop_column("carries_on")
    with op.batch_alter_table("runs", schema=None) as batch_op:
        batch_op.drop_index(op.f("ix_runs_follow_up_id"))
        batch_op.drop_constraint(RUN_FK, type_="foreignkey")
        batch_op.drop_column("worked_seconds")
        batch_op.drop_column("round_progress")
        batch_op.drop_column("round")
        batch_op.drop_column("quiet")
        batch_op.drop_column("follow_up_id")
    op.drop_table("follow_ups")
