"""A backup model per bot (used for the rest of a run when its model's provider is down or over its
limit), and why a run failed (`runs.error_code`: "limit" runs can be continued where they stopped).

Revision ID: d1f4b7e9a2c5
Revises: c7e2a9d4f816
Create Date: 2026-12-01 14:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d1f4b7e9a2c5"
down_revision: str | Sequence[str] | None = "c7e2a9d4f816"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "bots", sa.Column("backup_model_id", sa.String(length=200), server_default=sa.text("''"), nullable=False)
    )
    op.add_column("runs", sa.Column("error_code", sa.String(length=20), nullable=True))


def downgrade() -> None:
    op.drop_column("runs", "error_code")
    op.drop_column("bots", "backup_model_id")
