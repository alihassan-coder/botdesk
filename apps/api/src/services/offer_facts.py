"""What stays true when a bot does by itself what an offer is about (ADR 0065), for this bot and this person as things
are now: how much it and the teammates it asks do without asking, and whether it needs their computer. The card says it
before they say yes, so it's read again each time the card is shown."""

import uuid
from collections.abc import Collection, Sequence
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
from src.plugins.team import TEAM_PLUGIN_ID
from src.runtime.policy import strictest_level
from src.services import approval_rule_service, default_model
from src.services.approval_rule_service import RuleView
from src.services.binding_service import bindings_of


@dataclass(frozen=True)
class Facts:
    security_level: SecurityLevel  # the strictest of the bot's and the organization's
    without_asking: tuple[str, ...]  # what it asks for at this level, and was always allowed
    computer_agent: str | None  # the AI tool on their computer it can't start without


@dataclass(frozen=True)
class Teammate:
    name: str
    without_asking: tuple[str, ...]


@dataclass(frozen=True)
class Teammates:
    """What goes without asking when the bot gives a teammate a part of the work: a teammate's run is never looser
    than the run that asked it, but what was always allowed is allowed to each bot by itself."""

    teammates: tuple[Teammate, ...] = ()  # those that worked on it, where there's something to say
    other_teammates: bool = False  # another one it could ask does something without asking too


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
    level = _level_of(org, bot)
    rules = await _always_allowed(db, org.id, bot.id, user_id, registry)
    allowed = _worth_saying(rules.get(bot.id, []), level, level)
    return Facts(level, allowed, await _computer_agent(db, org.id, bot, user_id, settings, secrets))


async def teammates(
    db: AsyncSession,
    org: Organization,
    bot_id: uuid.UUID,
    user_id: uuid.UUID,
    worked: Collection[uuid.UUID],
    *,
    registry: ToolRegistry,
) -> Teammates:
    """`worked`: the other bots that did a part of it, the times it was asked for."""
    team_tool = (await bindings_of(db, bot_id)).get(TEAM_PLUGIN_ID)
    if team_tool is None or not team_tool.enabled:
        return Teammates()
    level = _level_of(org, await db.get_one(Bot, bot_id))
    rules = await _always_allowed(db, org.id, None, user_id, registry)
    others = await db.scalars(select(Bot).where(Bot.id.in_(rules), Bot.id != bot_id).order_by(Bot.name, Bot.id))
    said = {bot: _worth_saying(rules[bot.id], level, strictest_level(level, _level_of(org, bot))) for bot in others}
    return Teammates(
        teammates=tuple(Teammate(bot.name, does) for bot, does in said.items() if does and bot.id in worked),
        other_teammates=any(does and bot.id not in worked for bot, does in said.items()),
    )


def _level_of(org: Organization, bot: Bot) -> SecurityLevel:
    return strictest_level(cast("SecurityLevel", bot.security_level), cast("SecurityLevel", org.max_security_level))


@dataclass(frozen=True)
class _Allowed:
    words: str
    on_computer: bool


def _worth_saying(allowed: Sequence[_Allowed], level: SecurityLevel, own: SecurityLevel) -> tuple[str, ...]:
    """What goes without asking though the card, which goes by `level`, says or lets people think that it asks. `own`:
    the level of the bot these rules are for, which counts none when it only reads. On Autonomous a command or an
    address on the person's computer still asks; the rest of what a rule can cover goes by itself there anyway."""
    if own == "read-only" or level not in ("ask-before-acting", "autonomous"):
        return ()
    return tuple(dict.fromkeys(each.words for each in allowed if level == "ask-before-acting" or each.on_computer))


async def _always_allowed(
    db: AsyncSession, org_id: uuid.UUID, bot_id: uuid.UUID | None, user_id: uuid.UUID, registry: ToolRegistry
) -> dict[uuid.UUID, list[_Allowed]]:
    """By bot (None: all of them), the saved rules ("Always allow", or trust it earned) that count when it works for
    this person: not those on a colleague's account or computer."""
    views = await approval_rule_service.list_rules(db, org_id=org_id, bot_id=bot_id)
    accounts = [view.rule.connection_id for view in views if view.rule.connection_id]
    others = await db.scalars(
        select(Connection.id).where(
            Connection.id.in_(accounts), Connection.owner_kind == "member", Connection.owner_user_id != user_id
        )
    )
    not_theirs = set(others)
    found: dict[uuid.UUID, list[_Allowed]] = {}
    for view in views:
        rule, on_computer = view.rule, view.rule.desktop_id is not None
        counts = rule.created_by == user_id if on_computer else registry.get(rule.tool_name) is not None
        if counts and rule.connection_id not in not_theirs:
            found.setdefault(rule.bot_id, []).append(_Allowed(_in_words(view, registry), on_computer))
    return found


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
