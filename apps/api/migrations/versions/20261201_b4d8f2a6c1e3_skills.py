"""Skills (ADR 0025): the organization's library of skills, and which bots have each.

Revision ID: b4d8f2a6c1e3
Revises: a3c7e1f9d254
Create Date: 2026-12-01 10:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "b4d8f2a6c1e3"
down_revision: str | Sequence[str] | None = "a3c7e1f9d254"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "skills",
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column(
            "files", sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"), nullable=False
        ),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("source_ref", sa.String(length=300), nullable=True),
        sa.Column("source_hash", sa.String(length=128), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], name="fk_skills_created_by_users", ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name="fk_skills_org_id_organizations", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_skills"),
        sa.UniqueConstraint("org_id", "name", name="uq_skills_org_id_name"),
    )
    op.create_index("ix_skills_org_id", "skills", ["org_id"])
    op.create_table(
        "bot_skills",
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("bot_id", sa.Uuid(), nullable=False),
        sa.Column("skill_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["bot_id"], ["bots.id"], name="fk_bot_skills_bot_id_bots", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name="fk_bot_skills_org_id_organizations", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["skill_id"], ["skills.id"], name="fk_bot_skills_skill_id_skills", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_bot_skills"),
        sa.UniqueConstraint("bot_id", "skill_id", name="uq_bot_skills_bot_id_skill_id"),
    )
    op.create_index("ix_bot_skills_skill_id", "bot_skills", ["skill_id"])


def downgrade() -> None:
    op.drop_index("ix_bot_skills_skill_id", table_name="bot_skills")
    op.drop_table("bot_skills")
    op.drop_index("ix_skills_org_id", table_name="skills")
    op.drop_table("skills")
