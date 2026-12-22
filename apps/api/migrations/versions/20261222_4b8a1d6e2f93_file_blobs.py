"""file_blobs: the built-in storage's bytes (ADR 0039)

Revision ID: 4b8a1d6e2f93
Revises: e6b0c4d92f17
Create Date: 2026-12-22

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "4b8a1d6e2f93"
down_revision: str | Sequence[str] | None = "e6b0c4d92f17"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "file_blobs",
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("storage_key", sa.String(length=600), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_file_blobs_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("org_id", "storage_key", name=op.f("pk_file_blobs")),
    )


def downgrade() -> None:
    op.drop_table("file_blobs")
