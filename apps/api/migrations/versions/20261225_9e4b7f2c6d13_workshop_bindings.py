"""Bots that make files (ADR 0053): the "Make files" plugin switched on for every bot.

Revision ID: 9e4b7f2c6d13
Revises: 8c2f6b0d9e34
Create Date: 2026-12-25 12:40:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "9e4b7f2c6d13"
down_revision: str | Sequence[str] | None = "8c2f6b0d9e34"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WORKSHOP = "workshop"


def upgrade() -> None:
    """Data only: every bot gets the plugin switched on (new bots get it from `bot_service.create_bot`). Its Tools
    tab can switch it off. An older version of BotDesk, still running meanwhile, knows no such plugin and leaves
    the binding out."""
    new_id = {"sqlite": "lower(hex(randomblob(16)))"}.get(op.get_bind().dialect.name, "gen_random_uuid()")
    op.execute(
        sa.text(
            # One statement: a bot added meanwhile by the running version isn't missed or met twice.
            "INSERT INTO bot_tools (id, org_id, bot_id, plugin_id, enabled, created_by, created_at, updated_at) "  # noqa: S608
            f"SELECT {new_id}, bots.org_id, bots.id, :plugin, :on, bots.created_by, CURRENT_TIMESTAMP, "
            "CURRENT_TIMESTAMP FROM bots WHERE NOT EXISTS "
            "(SELECT 1 FROM bot_tools AS has WHERE has.bot_id = bots.id AND has.plugin_id = :plugin)"
        ).bindparams(sa.bindparam("plugin", WORKSHOP, sa.String()), sa.bindparam("on", True, sa.Boolean()))
    )


def downgrade() -> None:
    op.execute(sa.text("DELETE FROM bot_tools WHERE plugin_id = :plugin").bindparams(plugin=WORKSHOP))
