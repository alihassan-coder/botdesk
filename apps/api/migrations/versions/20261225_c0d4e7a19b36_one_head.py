"""One head again: "bots that come back" was built beside the two migrations before it. Changes nothing itself.

Whoever joins the branches may chain them instead and delete this file.

Revision ID: c0d4e7a19b36
Revises: 6b1f4d8e2a57, 8c2f6b0d9e34
Create Date: 2026-12-25 13:10:00

"""

from collections.abc import Sequence

# revision identifiers, used by Alembic.
revision: str = "c0d4e7a19b36"
down_revision: str | Sequence[str] | None = ("6b1f4d8e2a57", "8c2f6b0d9e34")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
