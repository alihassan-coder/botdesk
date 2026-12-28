"""Approval rules, "Always allow" (ADR 0026): saving one while approving, a bot's list, removing one.

A rule is saved only by a person who may decide the approval it comes from: with their Approve
(`approval_service.decide`), or by saying yes when the bot asks for a promotion its approvals earned
(`trust_service.answer`, ADR 0041). Every member sees a bot's rules; owners, admins and whoever saved a rule may
remove it. What a rule may cover is `runtime.approval_rules`. Callers own the transaction.
"""

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.errors import BadRequest, Forbidden, NotFound
from src.models import Approval, ApprovalRule, Connection, Desktop, LocalTurn, Promotion, User
from src.models.desktop import LOCAL_AGENTS
from src.plugins.browser import BROWSER_PLUGIN_ID
from src.plugins.registry import RegisteredTool, ToolRegistry
from src.runtime import approval_rules, local_rules
from src.runtime.approval_rules import Kind, RuleRefused, RuleRow
from src.schemas.approval import ApprovalRuleOut, Decider

NOT_FOUND = "This rule doesn't exist any more."
ALWAYS_ASKS_HERE = "This can't be always allowed on your computer. Approve each one."
NOT_WHAT_WAS_OFFERED = "On your computer, only the command on the card can be always allowed."
NOT_THE_SITE = "On a website, only the site on the card can be always allowed."
NOT_THE_ADDRESS = "Only the address on the card can be always let through."
MAY_NOT_REMOVE = "Only owners, admins and whoever saved this rule can remove it."
# Rules saved before clicks on websites always asked (ADR 0041 §3) allow nothing, so nobody is shown one.
_STILL_ALLOWS = ApprovalRule.tool_name.not_like(f"{BROWSER_PLUGIN_ID}.%")


@dataclass(frozen=True)
class RuleView:
    rule: ApprovalRule
    creator: Decider | None
    account_label: str | None
    desktop_name: str | None = None  # the computer it's for, when it covers a local agent's command


def checked_prefix(tool: RegisteredTool, args: dict[str, Any], command_prefix: str | None) -> str | None:
    """The rule to save while approving this call: None for the whole tool, or its commands' first
    words. 400 with the reason when the fixed limits don't allow it."""
    try:
        return approval_rules.saved_prefix(tool, args, command_prefix)
    except RuleRefused as refused:
        raise BadRequest(str(refused)) from refused


async def save(
    db: AsyncSession,
    kind: Kind,
    *,
    org_id: uuid.UUID,
    bot_id: uuid.UUID,
    approval_id: uuid.UUID | None,
    user_id: uuid.UUID,
) -> ApprovalRule:
    """Save the rule for this bot and kind of action (`checked_prefix` first). The same rule again
    changes nothing. `approval_id`: the approval it was given with, or that earned it."""
    same = await db.scalar(
        select(ApprovalRule).where(
            ApprovalRule.bot_id == bot_id,
            ApprovalRule.tool_name == kind.tool_name,
            ApprovalRule.command_prefix.is_not_distinct_from(kind.command_prefix),
            ApprovalRule.connection_id.is_not_distinct_from(kind.connection_id),
        )
    )
    if same is not None:
        return same
    rule = ApprovalRule(
        org_id=org_id,
        bot_id=bot_id,
        tool_name=kind.tool_name,
        command_prefix=kind.command_prefix,
        connection_id=kind.connection_id,
        created_by=user_id,
        approval_id=approval_id,
    )
    db.add(rule)
    await db.flush()
    return rule


async def save_for_computer(
    db: AsyncSession, approval: Approval, *, user_id: uuid.UUID, covered: str, wanted: str | None
) -> None:
    """Save the rule for what a local agent asked about, a command (ADR 0056), a site (ADR 0058) or an address a page
    sends to (ADR 0064): this bot, that agent, that computer. The same rule again changes nothing. `covered`:
    `coverable` of the approval. `wanted`: what the person's card said, which must be what is saved."""
    saved = local_rules.offered(covered)
    if wanted is not None and wanted.strip() != saved:
        if local_rules.is_for_an_address(approval.tool_name):
            raise BadRequest(NOT_THE_ADDRESS)
        raise BadRequest(NOT_THE_SITE if local_rules.is_for_a_site(approval.tool_name) else NOT_WHAT_WAS_OFFERED)
    desktop_id = await db.scalar(select(LocalTurn.desktop_id).where(LocalTurn.id == approval.local_turn_id))
    if desktop_id is None:  # unlinked meanwhile
        raise BadRequest(ALWAYS_ASKS_HERE)
    if await on_computer(db, approval.bot_id, desktop_id, approval.tool_name, covered) is not None:
        return
    db.add(
        ApprovalRule(
            org_id=approval.org_id,
            bot_id=approval.bot_id,
            tool_name=approval.tool_name,
            command_prefix=saved,
            desktop_id=desktop_id,
            created_by=user_id,
            approval_id=approval.id,
        )
    )
    await db.flush()


def coverable(approval: Approval) -> str:
    """The command, site or address a local agent asks about, when it may be always allowed. 400 when it can't."""
    covered = local_rules.rule_for(approval.tool_name, approval.args)
    if covered is None:
        raise BadRequest(ALWAYS_ASKS_HERE)
    return covered


async def denied_on_computer(db: AsyncSession, approval: Approval) -> None:
    """A person said no to a command a rule covers (it asks again after outside text), to a site another card
    just allowed, or to an address that asked because something else was sent with it: the rule goes, as one does for
    any other tool (ADR 0041 §3)."""
    desktop_id = await db.scalar(select(LocalTurn.desktop_id).where(LocalTurn.id == approval.local_turn_id))
    if desktop_id is None:
        return
    covering = [
        rule_id
        for covered in local_rules.all_covered(approval.tool_name, approval.args)
        for rule_id in await _covering(db, approval.bot_id, desktop_id, approval.tool_name, covered)
    ]
    if covering:
        await db.execute(delete(ApprovalRule).where(ApprovalRule.id.in_(covering)))


async def on_computer(
    db: AsyncSession, bot_id: uuid.UUID, desktop_id: uuid.UUID, tool_name: str, covered: str
) -> uuid.UUID | None:
    """The rule that lets this bot's local agent do this on this computer (`covered`: `local_rules.rule_for`)."""
    return next(iter(await _covering(db, bot_id, desktop_id, tool_name, covered)), None)


async def _covering(
    db: AsyncSession, bot_id: uuid.UUID, desktop_id: uuid.UUID, tool_name: str, covered: str
) -> list[uuid.UUID]:
    rows = await db.execute(
        select(ApprovalRule.id, ApprovalRule.command_prefix).where(
            ApprovalRule.bot_id == bot_id, ApprovalRule.desktop_id == desktop_id, ApprovalRule.tool_name == tool_name
        )
    )
    return [id_ for id_, saved in rows if saved and local_rules.covers(saved, covered)]


async def list_rules(db: AsyncSession, *, org_id: uuid.UUID, bot_id: uuid.UUID | None) -> list[RuleView]:
    """A bot's rules, or every bot's (None), oldest first, with who saved each and the account it covers."""
    of_the_bot = [ApprovalRule.bot_id == bot_id] if bot_id is not None else []
    rows = await db.execute(
        select(ApprovalRule, User.id, User.name, Connection.account_label, Desktop.name)
        .outerjoin(User, User.id == ApprovalRule.created_by)
        .outerjoin(Connection, Connection.id == ApprovalRule.connection_id)
        .outerjoin(Desktop, Desktop.id == ApprovalRule.desktop_id)
        .where(ApprovalRule.org_id == org_id, *of_the_bot, _STILL_ALLOWS)
        .order_by(ApprovalRule.created_at, ApprovalRule.id)
    )
    return [
        RuleView(
            rule=rule,
            creator=Decider(id=creator_id, name=creator_name) if creator_id else None,
            account_label=account_label,
            desktop_name=desktop_name,
        )
        for rule, creator_id, creator_name, account_label, desktop_name in rows
    ]


async def remove(
    db: AsyncSession, *, org_id: uuid.UUID, bot_id: uuid.UUID, rule_id: uuid.UUID, user_id: uuid.UUID, admin: bool
) -> ApprovalRule:
    """Remove a rule: its bot asks again from the next step of any run. `admin`: an owner or admin.
    Returns what it was."""
    rule = await db.scalar(
        select(ApprovalRule).where(
            ApprovalRule.id == rule_id, ApprovalRule.org_id == org_id, ApprovalRule.bot_id == bot_id
        )
    )
    if rule is None:
        raise NotFound(NOT_FOUND)
    if not admin and rule.created_by != user_id:
        raise Forbidden(MAY_NOT_REMOVE)
    await db.delete(rule)
    return rule


async def for_bot(db: AsyncSession, bot_id: uuid.UUID) -> tuple[RuleRow, ...]:
    """A bot's rules as a run's toolset carries them (one query): not those for commands on a member's own
    computer, which `on_computer` reads."""
    # Saved by a yes to the bot's question, from the same approval. (A question that a rule ticked by hand on
    # another card answered points at that rule too, and doesn't make it narrower.)
    earned = exists().where(
        Promotion.bot_id == bot_id,
        Promotion.rule_id == ApprovalRule.id,
        Promotion.approval_id.is_not_distinct_from(ApprovalRule.approval_id),
    )
    rows = await db.execute(
        select(
            ApprovalRule.id,
            ApprovalRule.tool_name,
            ApprovalRule.command_prefix,
            ApprovalRule.connection_id,
            earned.label("earned"),
        ).where(ApprovalRule.bot_id == bot_id, ApprovalRule.desktop_id.is_(None), _STILL_ALLOWS)
    )
    return tuple(
        RuleRow(
            id=row.id,
            tool_name=row.tool_name,
            command_prefix=row.command_prefix,
            connection_id=row.connection_id,
            earned=row.earned,
        )
        for row in rows
    )


def title_of(rule: ApprovalRule, registry: ToolRegistry) -> str:
    """What a rule lets the bot do, in people's words: its tool's title, or its name when the tool is gone."""
    if local_rules.is_for_a_site(rule.tool_name):
        return f"Use {rule.command_prefix} in its browser"
    if local_rules.is_for_an_address(rule.tool_name):
        return f"Let pages in its browser send {rule.command_prefix}"
    if rule.desktop_id is not None:
        agent = rule.tool_name.split(".")[1]
        return f"Run a command with {LOCAL_AGENTS.get(agent, agent)}"
    tool = registry.get(rule.tool_name)
    return tool.spec.title if tool else rule.tool_name


def command_of(rule: ApprovalRule) -> str | None:
    """The command it covers, or the words commands start with. None for a rule about anything else."""
    return None if local_rules.is_in_its_browser(rule.tool_name) else rule.command_prefix


def is_exact(rule: ApprovalRule) -> bool:
    """Whether it covers only the command as written, and not all that start with those words."""
    command = command_of(rule)
    return rule.desktop_id is not None and command is not None and not local_rules.is_script(command)


def asks_after_outside_text(rule: ApprovalRule) -> bool:
    """Of a rule on a member's computer: a command does, what's in the bot's browser doesn't (ADR 0058, 0064)."""
    return rule.desktop_id is not None and not local_rules.is_in_its_browser(rule.tool_name)


def rule_out(view: RuleView, registry: ToolRegistry) -> ApprovalRuleOut:
    rule = view.rule
    return ApprovalRuleOut(
        id=rule.id,
        bot_id=rule.bot_id,
        tool=rule.tool_name,
        title=title_of(rule, registry),
        command_prefix=command_of(rule),
        exact=is_exact(rule),
        connection_id=rule.connection_id,
        account_label=view.account_label or view.desktop_name,
        created_by=view.creator,
        created_at=rule.created_at,
    )
