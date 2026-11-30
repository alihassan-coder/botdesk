"""Approvals: an index for the history (an organization's approvals of every status, newest first,
a page at a time) and a partial index of pending approvals by `expires_at` for the every-minute
expiry check.

Revision ID: a3c7e1f9d254
Revises: e8f4a0c6b3d9
Create Date: 2026-11-30 18:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a3c7e1f9d254"
down_revision: str | Sequence[str] | None = "e8f4a0c6b3d9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Indexes only: no data changes."""
    op.create_index("ix_approvals_org_id_created_at", "approvals", ["org_id", "created_at"], unique=False)
    op.create_index(
        "ix_approvals_pending_expires_at",
        "approvals",
        ["expires_at"],
        unique=False,
        postgresql_where=sa.text("status = 'pending'"),
        sqlite_where=sa.text("status = 'pending'"),
    )


def downgrade() -> None:
    op.drop_index("ix_approvals_pending_expires_at", table_name="approvals")
    op.drop_index("ix_approvals_org_id_created_at", table_name="approvals")
