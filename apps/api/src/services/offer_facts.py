"""What stays true when a bot does by itself what an offer is about (ADR 0065), for this bot and this person as things
are now: how much it does without asking, and whether it needs their computer. The card says it before they say yes, so
it's read again each time the card is shown."""

import uuid
from dataclasses import dataclass
from typing import cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import Settings
from src.core.secrets import SecretBox
from src.models import Bot, Connection, Organization
from src.models.bot import SecurityLevel
from src.models.desktop import parse_local_agent_model
from src.plugins.registry import ToolRegistry
from src.runtime.policy import strictest_level
from src.services import approval_rule_service, default_model
from src.services.approval_rule_service import RuleView


@dataclass(frozen=True)
class Facts:
    security_level: SecurityLevel  # the strictest of the bot's and the organization's
    without_asking: tuple[str, ...]  # what it asks for at this level, and was always allowed
    computer_agent: str | None  # the AI tool on their computer it can't start without


async def facts(
    db: AsyncSession,
    org: Organization,
    bot_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    registry: ToolRegistry,
    settings: Settings,
    secrets: SecretBox,
) -> Facts:
    bot = await db.get_one(Bot, bot_id)
    level = strictest_level(cast("SecurityLevel", bot.security_level), cast("SecurityLevel", org.max_security_level))
    allowed: tuple[str, ...] = ()
    if level == "ask-before-acting":  # a stricter one never does it, a looser one does it anyway
        allowed = await _always_allowed(db, org.id, bot.id, user_id, registry)
    return Facts(level, allowed, await _computer_agent(db, org.id, bot, user_id, settings, secrets))


async def _always_allowed(
    db: AsyncSession, org_id: uuid.UUID, bot_id: uuid.UUID, user_id: uuid.UUID, registry: ToolRegistry
) -> tuple[str, ...]:
    """Its saved rules ("Always allow", or trust it earned) that count when it works for this person: not those on a
    colleague's account or computer."""
    views = await approval_rule_service.list_rules(db, org_id=org_id, bot_id=bot_id)
    accounts = [view.rule.connection_id for view in views if view.rule.connection_id]
    others = await db.scalars(
        select(Connection.id).where(
            Connection.id.in_(accounts), Connection.owner_kind == "member", Connection.owner_user_id != user_id
        )
    )
    not_theirs = set(others)
    said = [
        _in_words(view, registry)
        for view in views
        if view.rule.connection_id not in not_theirs
        and (view.rule.desktop_id is None or view.rule.created_by == user_id)
        and (view.rule.desktop_id is not None or registry.get(view.rule.tool_name) is not None)
    ]
    return tuple(dict.fromkeys(said))


def _in_words(view: RuleView, registry: ToolRegistry) -> str:
    """Like "Run a command (git status …)", "Send an email (sales@acme.dev)"."""
    command = approval_rule_service.command_of(view.rule)
    if command and not approval_rule_service.is_exact(view.rule):
        command += " \u2026"
    about = ", ".join(filter(None, [command, view.account_label or view.desktop_name]))
    title = approval_rule_service.title_of(view.rule, registry)
    return f"{title} ({about})" if about else title


async def _computer_agent(
    db: AsyncSession, org_id: uuid.UUID, bot: Bot, user_id: uuid.UUID, settings: Settings, secrets: SecretBox
) -> str | None:
    """Of the bot's model, or of the one somebody chose for the organization. A backup or a key works without it."""
    if bot.backup_model_id:
        return None
    chosen = [bot.model_id]
    if not bot.model_id:
        there = await default_model.choices_for(db, settings, secrets, org_id, user_id, local_agents="none")
        chosen = [] if there.keys or there.own_keys else [*there.chosen]
    agents = [local.agent for model_id in chosen if (local := parse_local_agent_model(model_id))]
    return agents[0] if agents else None
