"""Usage records keep the prompt cache: how many input tokens the provider read from its prompt
cache, and how many it wrote to it. Both are part of `input_tokens` and priced on their own.

Revision ID: bd53a45a5b45
Revises: a7c1e4f9b2d6
Create Date: 2026-12-03 16:02:24

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "bd53a45a5b45"
down_revision: str | Sequence[str] | None = "a7c1e4f9b2d6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("usage_records", sa.Column("cache_read_tokens", sa.Integer(), server_default="0", nullable=False))
    op.add_column("usage_records", sa.Column("cache_write_tokens", sa.Integer(), server_default="0", nullable=False))


def downgrade() -> None:
    op.drop_column("usage_records", "cache_write_tokens")
    op.drop_column("usage_records", "cache_read_tokens")
