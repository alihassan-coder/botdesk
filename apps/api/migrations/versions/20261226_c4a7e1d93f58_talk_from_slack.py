"""People talk to their bots from Slack (ADR 0063): the channel tables, and where a chat began.

Revision ID: c4a7e1d93f58
Revises: 7a2e9c4b5d18
Create Date: 2026-12-26 10:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "c4a7e1d93f58"
down_revision: str | Sequence[str] | None = "7a2e9c4b5d18"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")
WHEN = sa.DateTime(timezone=True)


def _to(table: str, column: str, target: str, ondelete: str) -> sa.ForeignKeyConstraint:
    name = op.f(f"fk_{table}_{column}_{target}")
    return sa.ForeignKeyConstraint([column], [f"{target}.id"], name=name, ondelete=ondelete)


def upgrade() -> None:
    """Safe while the old version runs: new tables, and new columns that may be empty."""
    if op.get_bind().dialect.name == "postgresql":  # rather fail and be tried again than hold up every chat
        op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        "channel_apps",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", WHEN, nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("external_id", sa.String(length=120), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("about", JSON, nullable=False),
        sa.Column("sealed_keys", sa.Text(), nullable=False),
        sa.Column("keys_version", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=20), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("shared_since", WHEN, nullable=True),
        sa.Column("approvals", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("last_heard_at", WHEN, nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        _to("channel_apps", "org_id", "organizations", "CASCADE"),
        _to("channel_apps", "created_by", "users", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_channel_apps")),
        sa.UniqueConstraint("kind", "external_id", name="uq_channel_apps_kind_external_id"),
    )
    op.create_index(op.f("ix_channel_apps_org_id"), "channel_apps", ["org_id"])
    op.create_table(
        "channel_accounts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", WHEN, nullable=False),
        sa.Column("channel_app_id", sa.Uuid(), nullable=False),
        sa.Column("external_user_id", sa.String(length=64), nullable=False),
        sa.Column("external_team_id", sa.String(length=64), nullable=False),
        sa.Column("external_dm_id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("shown_name", sa.String(length=200), nullable=False),
        sa.Column("first_bot_id", sa.Uuid(), nullable=True),
        sa.Column("may_approve", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("linked_at", WHEN, nullable=False),
        _to("channel_accounts", "channel_app_id", "channel_apps", "CASCADE"),
        _to("channel_accounts", "user_id", "users", "CASCADE"),
        _to("channel_accounts", "first_bot_id", "bots", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_channel_accounts")),
        sa.UniqueConstraint("channel_app_id", "external_user_id", name="uq_channel_accounts_app_external_user"),
        sa.UniqueConstraint("channel_app_id", "user_id", name="uq_channel_accounts_app_user"),
    )
    op.create_index(op.f("ix_channel_accounts_user_id"), "channel_accounts", ["user_id"])
    op.create_table(
        "channel_link_codes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", WHEN, nullable=False),
        sa.Column("channel_app_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", WHEN, nullable=False),
        sa.Column("claimed_by", sa.String(length=64), nullable=True),
        _to("channel_link_codes", "channel_app_id", "channel_apps", "CASCADE"),
        _to("channel_link_codes", "user_id", "users", "CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_channel_link_codes")),
        sa.UniqueConstraint("channel_app_id", "user_id", name="uq_channel_link_codes_app_user"),
    )
    op.create_index(op.f("ix_channel_link_codes_user_id"), "channel_link_codes", ["user_id"])
    op.create_index(op.f("ix_channel_link_codes_code_hash"), "channel_link_codes", ["code_hash"], unique=True)
    op.create_table(
        "channel_chats",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", WHEN, nullable=False),
        sa.Column("channel_app_id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("thread_id", sa.Uuid(), nullable=False),
        sa.Column("external_chat_id", sa.String(length=64), nullable=False),
        sa.Column("external_thread_id", sa.String(length=64), nullable=True),
        sa.Column("sent_up_to", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("last_used_at", WHEN, nullable=False),
        sa.Column("try_at", WHEN, nullable=True),
        sa.Column("failures", sa.Integer(), server_default=sa.text("0"), nullable=False),
        _to("channel_chats", "channel_app_id", "channel_apps", "CASCADE"),
        _to("channel_chats", "account_id", "channel_accounts", "CASCADE"),
        _to("channel_chats", "thread_id", "threads", "CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_channel_chats")),
        sa.UniqueConstraint("channel_app_id", "external_chat_id", "external_thread_id", name="uq_channel_chats_thread"),
        sa.UniqueConstraint("thread_id", name=op.f("uq_channel_chats_thread_id")),
    )
    op.create_index(op.f("ix_channel_chats_account_id"), "channel_chats", ["account_id"])
    op.create_table(
        "channel_updates",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", WHEN, nullable=False),
        sa.Column("channel_app_id", sa.Uuid(), nullable=False),
        sa.Column("external_chat_id", sa.String(length=64), nullable=False),
        sa.Column("external_message_id", sa.String(length=64), nullable=False),
        sa.Column("external_thread_id", sa.String(length=64), nullable=True),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("state", sa.String(length=20), nullable=False),
        _to("channel_updates", "channel_app_id", "channel_apps", "CASCADE"),
        _to("channel_updates", "account_id", "channel_accounts", "CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_channel_updates")),
        sa.UniqueConstraint(
            "channel_app_id", "external_chat_id", "external_message_id", name="uq_channel_updates_message"
        ),
    )
    op.create_index("ix_channel_updates_created_at", "channel_updates", ["created_at"])
    op.create_index(op.f("ix_channel_updates_account_id"), "channel_updates", ["account_id"])
    op.create_table(
        "channel_deliveries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", WHEN, nullable=False),
        sa.Column("chat_id", sa.Uuid(), nullable=False),
        sa.Column("subject", sa.String(length=20), nullable=False),
        sa.Column("subject_id", sa.Uuid(), nullable=False),
        sa.Column("part", sa.Integer(), nullable=False),
        sa.Column("mark", sa.String(length=64), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=20), nullable=False),
        sa.Column("external_message_id", sa.String(length=64), nullable=True),
        sa.Column("external_file_id", sa.String(length=64), nullable=True),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("updated_at", WHEN, nullable=False),
        _to("channel_deliveries", "chat_id", "channel_chats", "CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_channel_deliveries")),
        sa.UniqueConstraint("chat_id", "subject", "subject_id", "part", name="uq_channel_deliveries_once"),
    )
    op.create_index("ix_channel_deliveries_created_at", "channel_deliveries", ["created_at"])
    with op.batch_alter_table("threads", schema=None) as batch_op:
        batch_op.add_column(sa.Column("began_in", sa.String(length=20), nullable=True))
    with op.batch_alter_table("routines", schema=None) as batch_op:
        batch_op.add_column(sa.Column("thread_id", sa.Uuid(), nullable=True))
        batch_op.create_foreign_key(
            op.f("fk_routines_thread_id_threads"), "threads", ["thread_id"], ["id"], ondelete="SET NULL"
        )
        batch_op.create_index(op.f("ix_routines_thread_id"), ["thread_id"])


def downgrade() -> None:
    """The chats stay, as DMs like any other; only what ties them to Slack goes."""
    with op.batch_alter_table("routines", schema=None) as batch_op:
        batch_op.drop_index(op.f("ix_routines_thread_id"))
        batch_op.drop_constraint(op.f("fk_routines_thread_id_threads"), type_="foreignkey")
        batch_op.drop_column("thread_id")
    with op.batch_alter_table("threads", schema=None) as batch_op:
        batch_op.drop_column("began_in")
    for table in (
        "channel_deliveries",
        "channel_updates",
        "channel_chats",
        "channel_link_codes",
        "channel_accounts",
        "channel_apps",
    ):
        op.drop_table(table)
