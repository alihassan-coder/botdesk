"""Approval rules, "Always allow" (ADR 0026): saving one while approving, a bot's list, removing one.

A rule is saved only by a person who may decide the approval it comes from: with their Approve
(`approval_service.decide`), or by saying yes when the bot asks for a promotion its approvals earned
(`trust_service.answer`, ADR 0041). Every member sees a bot's rules; owners, admins and whoever saved a rule may
remove it. What a rule may cover is `runtime.approval_rules`. Callers own the transaction.
"""

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.errors import BadRequest, Forbidden, NotFound
from src.models import ApprovalRule, Connection, Promotion, User
from src.plugins.browser import BROWSER_PLUGIN_ID
from src.plugins.registry import RegisteredTool, ToolRegistry
from src.runtime import approval_rules
from src.runtime.approval_rules import Kind, RuleRefused, RuleRow
from src.schemas.approval import ApprovalRuleOut, Decider

NOT_FOUND = "This rule doesn't exist any more."
MAY_NOT_REMOVE = "Only owners, admins and whoever saved this rule can remove it."
# Rules saved before clicks on websites always asked (ADR 0041 §3) allow nothing, so nobody is shown one.
_STILL_ALLOWS = ApprovalRule.tool_name.not_like(f"{BROWSER_PLUGIN_ID}.%")


@dataclass(frozen=True)
class RuleView:
    rule: ApprovalRule
    creator: Decider | None
    account_label: str | None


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


async def list_rules(db: AsyncSession, *, org_id: uuid.UUID, bot_id: uuid.UUID) -> list[RuleView]:
    """A bot's rules, oldest first, with who saved each and the account it covers."""
    rows = await db.execute(
        select(ApprovalRule, User.id, User.name, Connection.account_label)
        .outerjoin(User, User.id == ApprovalRule.created_by)
        .outerjoin(Connection, Connection.id == ApprovalRule.connection_id)
        .where(ApprovalRule.org_id == org_id, ApprovalRule.bot_id == bot_id, _STILL_ALLOWS)
        .order_by(ApprovalRule.created_at, ApprovalRule.id)
    )
    return [
        RuleView(
            rule=rule,
            creator=Decider(id=creator_id, name=creator_name) if creator_id else None,
            account_label=account_label,
        )
        for rule, creator_id, creator_name, account_label in rows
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
    """A bot's rules as a run's toolset carries them (one query)."""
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
        ).where(ApprovalRule.bot_id == bot_id, _STILL_ALLOWS)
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


def rule_out(view: RuleView, registry: ToolRegistry) -> ApprovalRuleOut:
    rule = view.rule
    tool = registry.get(rule.tool_name)
    return ApprovalRuleOut(
        id=rule.id,
        bot_id=rule.bot_id,
        tool=rule.tool_name,
        title=tool.spec.title if tool else rule.tool_name,
        command_prefix=rule.command_prefix,
        connection_id=rule.connection_id,
        account_label=view.account_label,
        created_by=view.creator,
        created_at=rule.created_at,
    )
