"""An admin can say that an MCP server only works in its own app (ADR 0055). A column with a default: the version
running meanwhile isn't affected.

Revision ID: 5a9d3c7e1f42
Revises: b7c2e5f81a94
Create Date: 2026-12-25 12:30:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "5a9d3c7e1f42"
down_revision: str | Sequence[str] | None = "b7c2e5f81a94"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # It needs a moment alone with a table in use. Behind a long query it gives up, instead of making everybody
    # wait; run it again.
    if op.get_context().dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column("mcp_servers", sa.Column("own_app_only", sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    op.drop_column("mcp_servers", "own_app_only")
