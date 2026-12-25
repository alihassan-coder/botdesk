"""Apps an organization connects by the address of their API and a key (ADR 0060), and which address and key a call
to one was decided for. A new table and an empty column: the version running meanwhile isn't affected.

Revision ID: 2c7d9e5a1b68
Revises: 6b1f4d8e2a57
Create Date: 2026-12-25 14:20:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "2c7d9e5a1b68"
down_revision: str | Sequence[str] | None = "6b1f4d8e2a57"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "own_apis",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("short_id", sa.String(length=16), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("address", sa.String(length=2000), nullable=False),
        sa.Column("about", sa.Text(), nullable=False),
        sa.Column("key_kind", sa.String(length=20), nullable=False),
        sa.Column("key_name", sa.String(length=100), nullable=True),
        sa.Column("encrypted_key", sa.Text(), nullable=True),
        sa.Column("docs_url", sa.String(length=2000), nullable=True),
        sa.Column("docs_kind", sa.String(length=20), nullable=False),
        sa.Column("docs_problem", sa.Text(), nullable=True),
        sa.Column("docs_read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "operations",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column("operation_count", sa.Integer(), nullable=False),
        sa.Column("operations_left_out", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f("fk_own_apis_org_id_organizations"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_own_apis_created_by_users"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_own_apis")),
        sa.UniqueConstraint("short_id", name=op.f("uq_own_apis_short_id")),
        sa.UniqueConstraint("org_id", "name", name="uq_own_apis_org_id_name"),
    )
    op.create_index(op.f("ix_own_apis_org_id"), "own_apis", ["org_id"], unique=False)
    op.add_column("tool_executions", sa.Column("tied_to", sa.String(length=32), nullable=True))


def downgrade() -> None:
    op.drop_column("tool_executions", "tied_to")
    op.drop_index(op.f("ix_own_apis_org_id"), table_name="own_apis")
    op.drop_table("own_apis")
