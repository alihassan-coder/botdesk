"""Notifications on phones (Web Push, ADR 0048): the server's key pair, people's devices, what they were
told about, what they want to hear, and when each signed-in device was last looked at. Only new tables and
an empty column: the version running meanwhile isn't affected.

Revision ID: 7d1e5c9a3b60
Revises: 4f8c1a6e93b7
Create Date: 2026-12-23 10:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7d1e5c9a3b60"
down_revision: str | Sequence[str] | None = "4f8c1a6e93b7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _belongs_to(table: str, column: str, other: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint([column], [f"{other}.id"], name=f"fk_{table}_{column}_{other}", ondelete="CASCADE")


def upgrade() -> None:
    # The new tables point at `users` and `sessions`, and `sessions` gets a column: each needs a moment alone with
    # them. Behind a long query it gives up, instead of making every sign-in wait behind it; then run it again.
    if op.get_context().dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        "push_keys",
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("public_key", sa.String(length=120), nullable=False),
        sa.Column("encrypted_private_key", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_push_keys"),
    )
    op.create_table(
        "push_subscriptions",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("endpoint", sa.String(length=1024), nullable=False),
        sa.Column("p256dh", sa.String(length=120), nullable=False),
        sa.Column("auth", sa.String(length=40), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        _belongs_to("push_subscriptions", "user_id", "users"),
        _belongs_to("push_subscriptions", "session_id", "sessions"),
        sa.PrimaryKeyConstraint("id", name="pk_push_subscriptions"),
        sa.UniqueConstraint("session_id", name="uq_push_subscriptions_session_id"),
        sa.UniqueConstraint("endpoint", name="uq_push_subscriptions_endpoint"),
    )
    op.create_index("ix_push_subscriptions_user_id", "push_subscriptions", ["user_id"], unique=False)
    op.create_table(
        "push_notices",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("subject_id", sa.Uuid(), nullable=False),
        sa.Column("tag", sa.String(length=80), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        _belongs_to("push_notices", "user_id", "users"),
        sa.PrimaryKeyConstraint("id", name="pk_push_notices"),
        sa.UniqueConstraint("user_id", "kind", "subject_id", name="uq_push_notices_once_per_person"),
    )
    op.create_table(
        "push_settings",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("approvals", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("finished", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("stuck", sa.Boolean(), server_default=sa.true(), nullable=False),
        _belongs_to("push_settings", "user_id", "users"),
        sa.PrimaryKeyConstraint("user_id", name="pk_push_settings"),
    )
    op.add_column("sessions", sa.Column("looked_at", sa.DateTime(timezone=True), nullable=True))  # last: see above


def downgrade() -> None:
    for table in ("push_settings", "push_notices", "push_subscriptions", "push_keys"):
        op.drop_table(table)
    with op.batch_alter_table("sessions") as sessions:
        sessions.drop_column("looked_at")
