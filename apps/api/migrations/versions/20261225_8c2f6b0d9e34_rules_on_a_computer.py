"""Always allow for a member's own AI tool (ADR 0056): the computer a rule is for. An empty column, no default: the
version running meanwhile isn't affected (it never saves or reads such a rule).

Revision ID: 8c2f6b0d9e34
Revises: 5a9d3c7e1f42
Create Date: 2026-12-25 13:30:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "8c2f6b0d9e34"
down_revision: str | Sequence[str] | None = "5a9d3c7e1f42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DESKTOP = "fk_approval_rules_desktop_id_desktops"


def upgrade() -> None:
    # Both tables need a moment alone. Behind a long query it gives up, instead of making everybody wait; run it
    # again.
    if op.get_context().dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '5s'")
    with op.batch_alter_table("approval_rules") as rules:
        rules.add_column(sa.Column("desktop_id", sa.Uuid(), nullable=True))
        rules.create_foreign_key(DESKTOP, "desktops", ["desktop_id"], ["id"], ondelete="CASCADE")


def downgrade() -> None:
    # Without its computer, such a rule would say more than the person did.
    op.execute("DELETE FROM approval_rules WHERE desktop_id IS NOT NULL")
    with op.batch_alter_table("approval_rules") as rules:
        rules.drop_constraint(DESKTOP, type_="foreignkey")
        rules.drop_column("desktop_id")
