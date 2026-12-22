"""The index the away report reads finished runs by.

On its own, after the columns, and built without locking `runs` on Postgres (CONCURRENTLY): the version still
running keeps starting and finishing runs meanwhile. That can't happen inside a transaction, so whatever was
migrated before it is committed first. A build that was cut short leaves an unusable index behind: running this
again drops it and starts over.

Revision ID: c8b1f4a7e2d5
Revises: a4e8c2f6d1b9
Create Date: 2026-12-22 16:45:00

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c8b1f4a7e2d5"
down_revision: str | Sequence[str] | None = "a4e8c2f6d1b9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INDEX, COLUMNS = "ix_runs_requester_id_finished_at", ["requester_id", "finished_at"]


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        op.create_index(INDEX, "runs", COLUMNS)
        return
    with op.get_context().autocommit_block():
        op.drop_index(INDEX, table_name="runs", if_exists=True, postgresql_concurrently=True)
        op.create_index(INDEX, "runs", COLUMNS, postgresql_concurrently=True)


def downgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        op.drop_index(INDEX, table_name="runs")
        return
    with op.get_context().autocommit_block():
        op.drop_index(INDEX, table_name="runs", if_exists=True, postgresql_concurrently=True)
