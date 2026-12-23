"""Computers that are always on (ADR 0052): which desktops they are, and the codes that link them. A new table
and a column with a default: the version running meanwhile isn't affected.

Revision ID: b7c2e5f81a94
Revises: e3b7a90d5c24
Create Date: 2026-12-23 14:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b7c2e5f81a94"
down_revision: str | Sequence[str] | None = "e3b7a90d5c24"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

USER = "fk_desktop_link_codes_user_id_users"


def upgrade() -> None:
    # Both need a moment alone with a table in use (`users`, `desktops`). Behind a long query they give up, instead
    # of making everybody wait; run it again.
    if op.get_context().dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        "desktop_link_codes",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=USER, ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id", name="pk_desktop_link_codes"),
        sa.UniqueConstraint("code_hash", name="uq_desktop_link_codes_code_hash"),
    )
    op.add_column("desktops", sa.Column("always_on", sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    with op.batch_alter_table("desktops") as desktops:
        desktops.drop_column("always_on")
    op.drop_table("desktop_link_codes")
