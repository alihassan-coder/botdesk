"""The bot's browser window beside an approval (ADR 0064). A new table: the version running meanwhile isn't affected.

Revision ID: 5c8e1b7f4a29
Revises: c4a7e1d93f58
Create Date: 2026-12-26 18:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "5c8e1b7f4a29"
down_revision: str | Sequence[str] | None = "c4a7e1d93f58"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":  # rather fail and be tried again than hold up every run
        op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        "approval_pictures",
        sa.Column("approval_id", sa.Uuid(), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.ForeignKeyConstraint(
            ["approval_id"],
            ["approvals.id"],
            name=op.f("fk_approval_pictures_approval_id_approvals"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("approval_id", name=op.f("pk_approval_pictures")),
    )


def downgrade() -> None:
    op.drop_table("approval_pictures")
