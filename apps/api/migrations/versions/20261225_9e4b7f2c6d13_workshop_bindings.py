"""Bots that make files (ADR 0053): the "Make files" plugin switched on for every bot.

Revision ID: 9e4b7f2c6d13
Revises: b7c2e5f81a94
Create Date: 2026-12-25 12:40:00

"""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "9e4b7f2c6d13"
down_revision: str | Sequence[str] | None = "b7c2e5f81a94"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WORKSHOP = "workshop"


def upgrade() -> None:
    """Data only: every bot gets the plugin switched on (new bots get it from `bot_service.create_bot`). Its Tools
    tab can switch it off. An older version of BotDesk, still running meanwhile, knows no such plugin and leaves
    the binding out."""
    connection = op.get_bind()
    bots = sa.table(
        "bots", sa.column("id", sa.Uuid()), sa.column("org_id", sa.Uuid()), sa.column("created_by", sa.Uuid())
    )
    bot_tools = sa.table(
        "bot_tools",
        sa.column("id", sa.Uuid()),
        sa.column("org_id", sa.Uuid()),
        sa.column("bot_id", sa.Uuid()),
        sa.column("plugin_id", sa.String()),
        sa.column("connection_id", sa.Uuid()),
        sa.column("enabled", sa.Boolean()),
        sa.column("created_by", sa.Uuid()),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    has_it = sa.exists().where(bot_tools.c.bot_id == bots.c.id, bot_tools.c.plugin_id == WORKSHOP)
    missing = connection.execute(sa.select(bots.c.id, bots.c.org_id, bots.c.created_by).where(~has_it)).all()
    if not missing:
        return
    now = datetime.now(UTC)
    op.bulk_insert(
        bot_tools,
        [
            {
                "id": uuid.uuid4(),
                "org_id": bot.org_id,
                "bot_id": bot.id,
                "plugin_id": WORKSHOP,
                "connection_id": None,
                "enabled": True,
                "created_by": bot.created_by,
                "created_at": now,
                "updated_at": now,
            }
            for bot in missing
        ],
    )


def downgrade() -> None:
    op.execute(sa.text("DELETE FROM bot_tools WHERE plugin_id = :plugin").bindparams(plugin=WORKSHOP))
