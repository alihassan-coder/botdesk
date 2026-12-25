"""What one person sees of a bot's trust (ADR 0041 §3): the record and the question on approval cards, and
the bot's page, its record as an employee. Everything is worked out from `trust_service.histories` now.

A question is shown only to people who may answer it. Kinds of action through a member's own account are
shown only to that member (the rules themselves are every member's to see, ADR 0026 §7), and what someone
said was wrong only in the chat they said it in.
"""

import uuid
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, cast

from botdesk_plugin_sdk import show_hidden
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import as_utc
from src.models import Approval, Bot, Connection, Organization, Promotion, User
from src.models.approval import ApprovalStatus
from src.models.bot import SecurityLevel
from src.models.promotion import LostReason, PromotionStatus
from src.plugins.registry import ToolRegistry
from src.runtime import approval_rules, trust
from src.runtime.approval_rules import Kind
from src.runtime.policy import POLICY, strictest_level
from src.runtime.trust import AlwaysAsks, Goal, Streak
from src.schemas.approval import ApprovalRecordOut, Decider, LastDecisionOut, PromotionOut
from src.schemas.trust import ActionKindOut, CountsOut, KindState, LatestDecisionOut, TrustOut
from src.services import approval_rule_service, approval_service
from src.services.approval_rule_service import RuleView
from src.services.approval_service import ApprovalView
from src.services.trust_service import History, chats_of, histories, kind_named, may_be_saved

LATEST = 3


@dataclass(frozen=True)
class ApprovalTrust:
    """What a card says to one person besides the approval itself."""

    record: ApprovalRecordOut | None = None
    promotion: PromotionOut | None = None


@dataclass(frozen=True)
class _Account:
    label: str
    member: uuid.UUID | None  # whose own it is; None: the bot's or the organization's


@dataclass(frozen=True)
class _Viewer:
    """Who is looking, and what they may answer: read once for everything on the screen."""

    user_id: uuid.UUID
    chats: set[uuid.UUID]
    accounts: Mapping[uuid.UUID, _Account]
    names: Mapping[uuid.UUID, str]
    registry: ToolRegistry
    goal: Goal

    def may_answer(self, chapter: Promotion) -> bool:
        return chapter.thread_id in self.chats and not self.someone_elses(chapter.connection_id)

    def account(self, connection_id: uuid.UUID | None) -> _Account | None:
        return self.accounts.get(connection_id) if connection_id else None

    def someone_elses(self, connection_id: uuid.UUID | None) -> bool:
        account = self.account(connection_id)
        return account is not None and account.member not in (None, self.user_id)

    def account_label(self, connection_id: uuid.UUID | None) -> str | None:
        account = self.account(connection_id)
        return account.label if account else None

    def decider(self, user_id: uuid.UUID | None) -> Decider | None:
        name = self.names.get(user_id) if user_id else None
        return Decider(id=user_id, name=name) if user_id and name is not None else None

    def promotion(self, chapter: Promotion) -> PromotionOut:
        tool = self.registry.get(chapter.tool_name)
        return PromotionOut(
            id=chapter.id,
            bot_id=chapter.bot_id,
            status=cast("PromotionStatus", chapter.status),
            tool=chapter.tool_name,
            title=tool.spec.title if tool else chapter.tool_name,
            command_prefix=chapter.command_prefix,
            account_label=self.account_label(chapter.connection_id),
            approvals=chapter.approvals,
            approved_by_you=chapter.approved_by == self.user_id,
            asks_again_after=(self.goal.for_tool(tool) if tool else self.goal).approvals,
            still_asks_when_tainted=tool is not None and approval_rules.still_asks_when_tainted(tool),
            reason=cast("LostReason | None", chapter.reason),
            detail=chapter.detail if chapter.thread_id in self.chats else None,
            settled_by=self.decider(chapter.settled_by),
            settled_at=chapter.settled_at,
            created_at=chapter.created_at,
            can_answer=self.may_answer(chapter),
        )


async def _viewer(
    db: AsyncSession,
    user_id: uuid.UUID,
    *,
    registry: ToolRegistry,
    goal: Goal,
    chapters: Collection[Promotion],
    accounts: Iterable[uuid.UUID | None] = (),
    people: Iterable[uuid.UUID | None] = (),
) -> _Viewer:
    """`accounts` and `people`: ids on the screen besides the chapters' own."""
    account_ids = {id_ for id_ in (*accounts, *(c.connection_id for c in chapters)) if id_}
    people_ids = {id_ for id_ in (*people, *(c.settled_by for c in chapters)) if id_}
    known_accounts: dict[uuid.UUID, _Account] = {}
    if account_ids:
        rows = await db.execute(
            select(Connection.id, Connection.account_label, Connection.owner_kind, Connection.owner_user_id).where(
                Connection.id.in_(account_ids)
            )
        )
        known_accounts = {
            row.id: _Account(row.account_label, row.owner_user_id if row.owner_kind == "member" else None)
            for row in rows
        }
    names: dict[uuid.UUID, str] = {}
    if people_ids:
        people_rows = await db.execute(select(User.id, User.name).where(User.id.in_(people_ids)))
        names = {row.id: row.name for row in people_rows}
    chats = await chats_of(db, user_id, {c.thread_id for c in chapters if c.thread_id})
    return _Viewer(user_id, chats, known_accounts, names, registry, goal)


# On approval cards


async def for_approvals(
    db: AsyncSession, views: Sequence[ApprovalView], *, user_id: uuid.UUID, registry: ToolRegistry, goal: Goal
) -> dict[uuid.UUID, ApprovalTrust]:
    """What these approvals' cards say to this person: the record under a waiting one, and under a decided
    one the bot's question, its answer, or what the decision took back. Few queries, however many cards."""
    approvals = [view.approval for view in views]
    if not approvals:
        return {}
    waiting = [approval for approval in approvals if approval.status == "pending"]
    known = await histories(db, org_id=approvals[0].org_id, bot_ids={approval.bot_id for approval in waiting})
    said = await _said_under(db, [approval.id for approval in approvals if approval.status != "pending"])
    viewer = await _viewer(
        db,
        user_id,
        registry=registry,
        goal=goal,
        chapters=said.values(),
        people=(decision.decided_by for history in known.values() for decision in history.decisions),
    )
    cards = {
        approval.id: ApprovalTrust(record=_record(approval, known[approval.bot_id], viewer)) for approval in waiting
    }
    for approval_id, chapter in said.items():
        if chapter.status != "offered" or viewer.may_answer(chapter):
            cards[approval_id] = ApprovalTrust(promotion=viewer.promotion(chapter))
    return cards


async def _said_under(db: AsyncSession, approval_ids: Collection[uuid.UUID]) -> dict[uuid.UUID, Promotion]:
    """The chapter each approval's card tells: the newest, and only while it's still so. One a person ended
    from the bot's page isn't news about the approval it once came from."""
    if not approval_ids:
        return {}
    rows = await db.scalars(
        select(Promotion)
        .where(
            Promotion.approval_id.in_(approval_ids),
            or_(
                Promotion.status.in_(("offered", "not-yet", "never", "lost")),
                and_(Promotion.status == "accepted", Promotion.rule_id.is_not(None)),
            ),
            Promotion.reason.is_distinct_from("asked"),
        )
        .order_by(Promotion.created_at, Promotion.id)
    )
    return {row.approval_id: row for row in rows if row.approval_id is not None}


def _record(approval: Approval, history: History, viewer: _Viewer) -> ApprovalRecordOut | None:
    """The one line of record on a waiting card. The count is only approvals that count towards a
    promotion, and only when this one would too: "you always say yes to these" is the wrong thing to read
    once a run has read outside text, or before a click on a website."""
    tool = viewer.registry.get(approval.tool_name)
    kind = approval_rules.kind_of(approval.tool_name, approval.args, approval.connection_id)
    if tool is None or kind is None:
        return None
    last = next((d for d in history.decisions if d.status != "expired" and d.is_a(kind)), None)
    if last is None:
        return None
    streak = Streak()
    plain = approval_rules.plain(approval.tool_name, approval.args)
    if plain and trust.counts(tool, approval.risk, tainted=approval.tainted):
        streak = history.streak(tool, kind)
    here = last.thread_id == approval.thread_id
    return ApprovalRecordOut(
        approved_in_a_row=streak.approvals,
        approved_by_you=streak.one_person == viewer.user_id,
        last=LastDecisionOut(
            status=last.status,
            note=last.note if here else None,
            decided_by=viewer.decider(last.decided_by) if here else None,
            decided_at=last.decided_at,
        ),
    )


# The bot's page


async def record(
    db: AsyncSession,
    *,
    org: Organization,
    bot: Bot,
    user_id: uuid.UUID,
    admin: bool,
    registry: ToolRegistry,
    goal: Goal,
) -> TrustOut:
    """What the bot does by itself, what it's earning, what it always asks for, the question it asks you,
    and the latest decisions in your chats. `admin`: an owner or admin, who may remove any rule."""
    history = (await histories(db, org_id=org.id, bot_ids=[bot.id]))[bot.id]
    rules = await approval_rule_service.list_rules(db, org_id=org.id, bot_id=bot.id)
    viewer = await _viewer(
        db,
        user_id,
        registry=registry,
        goal=goal,
        chapters=history.chapters,
        accounts=(decision.connection_id for decision in history.decisions),
    )
    yours = History(
        [d for d in history.decisions if not viewer.someone_elses(d.connection_id)],
        [c for c in history.chapters if not viewer.someone_elses(c.connection_id)],
    )
    kinds = [_by_itself(view, history, viewer, may_remove=admin or view.rule.created_by == user_id) for view in rules]
    question = next((c for c in yours.chapters if c.status == "offered" and viewer.may_answer(c)), None)
    said = [kind_named(view.rule) for view in rules] + ([kind_named(question)] if question else [])
    for kind in _kinds_seen(yours):
        if any(approval_rules.includes(each, kind) for each in said):
            continue
        if (standing := _without_a_rule(kind, yours, viewer)) is not None:
            kinds.append(standing)
    level = strictest_level(cast("SecurityLevel", bot.security_level), cast("SecurityLevel", org.max_security_level))
    return TrustOut(
        level=level,
        question=viewer.promotion(question) if question else None,
        kinds=sorted(kinds, key=_order),
        limits=_limits(level, bot),
        counts=_counts(yours),
        latest=await _latest(db, org_id=org.id, bot_id=bot.id, user_id=user_id),
    )


_STATES: tuple[KindState, ...] = ("by-itself", "asks-again", "on-its-way", "always-asks")


def _order(kind: ActionKindOut) -> tuple[int, float, str, str]:
    """What it does by itself first, then the kinds closest to being earned."""
    progress = kind.approved_in_a_row / kind.approvals_needed if kind.approvals_needed else 0
    return _STATES.index(kind.state), -progress, kind.title, kind.key


def _limits(level: SecurityLevel, bot: Bot) -> list[AlwaysAsks]:
    """What asks at this level whatever the bot's record is (ADR 0004, 0026). Clicks on websites do at
    Autonomous too, since they always come after reading a page. A bot with its own cloud computer has no
    browser of ours to click in."""
    risks: tuple[Literal["spend", "destructive", "credential"], ...] = ("spend", "destructive", "credential")
    asks: list[AlwaysAsks] = [risk for risk in risks if POLICY[level][risk] == "ask"]
    if not asks:
        return []
    return [*asks, "outside"] if bot.computer == "cloud" else [*asks, "websites", "outside"]


def _kinds_seen(history: History) -> list[Kind]:
    """Every kind of action people decided about or a chapter is about, each once."""
    seen = (
        *(approval_rules.kind_of(d.tool_name, d.args, d.connection_id) for d in history.decisions),
        *(kind_named(chapter) for chapter in history.chapters),
    )
    return list(dict.fromkeys(kind for kind in seen if kind is not None))


def _counts(history: History, kind: Kind | None = None) -> CountsOut:
    seen = Counter(d.status for d in history.decisions if kind is None or d.is_a(kind))
    return CountsOut(approved=seen["approved"], edited=seen["edited"], denied=seen["denied"], expired=seen["expired"])


def _key(kind: Kind) -> str:
    return "|".join((kind.tool_name, kind.command_prefix or "", str(kind.connection_id or "")))


def _by_itself(view: RuleView, history: History, viewer: _Viewer, *, may_remove: bool) -> ActionKindOut:
    rule, kind = view.rule, kind_named(view.rule)
    tool = viewer.registry.get(rule.tool_name)
    return ActionKindOut(
        key="|".join((_key(kind), *([str(rule.desktop_id)] if rule.desktop_id else []))),
        state="by-itself",
        tool=rule.tool_name,
        title=approval_rule_service.title_of(rule, viewer.registry),
        command_prefix=approval_rule_service.command_of(rule),
        exact=approval_rule_service.is_exact(rule),
        account_label=view.account_label or view.desktop_name,
        since=rule.created_at,
        rule_id=rule.id,
        saved_by=view.creator,
        can_remove=may_remove,
        still_asks_when_tainted=approval_rule_service.asks_after_outside_text(rule)
        or (tool is not None and approval_rules.still_asks_when_tainted(tool)),
        counts=_counts(history, kind),
    )


def _without_a_rule(kind: Kind, history: History, viewer: _Viewer) -> ActionKindOut | None:
    """Where a kind the bot still asks about stands. None for one that needs no line of its own: its tool is
    gone, or a fixed limit (spending, deleting for good…) already says it."""
    tool = viewer.registry.get(kind.tool_name)
    if tool is None or not may_be_saved(tool, kind):
        return None
    why = trust.always_asks(tool, kind, history.decisions)
    never, newest = history.never(kind), history.newest(kind)
    state: KindState = "always-asks" if why else "on-its-way"
    chapter: Promotion | None = None
    if never is not None:
        state, why, chapter = "always-asks", "never", never
    elif newest is not None and newest.status == "lost":
        state, why, chapter = "asks-again", None, newest
    standing = ActionKindOut(
        key=_key(kind),
        state=state,
        tool=kind.tool_name,
        title=tool.spec.title,
        command_prefix=kind.command_prefix,
        account_label=viewer.account_label(kind.connection_id),
        still_asks_when_tainted=approval_rules.still_asks_when_tainted(tool),
        why=why,
        counts=_counts(history, kind),
        promotion=viewer.promotion(chapter) if chapter else None,
    )
    if state == "always-asks" or not trust.earnable(tool, kind):  # no progress towards what it can't be given
        return standing
    streak, needed = history.streak(tool, kind), viewer.goal.for_tool(tool)
    return standing.model_copy(
        update={
            "approved_in_a_row": streak.approvals,
            "approvals_needed": needed.approvals,
            "days": streak.days,
            "days_needed": needed.days,
        }
    )


async def _latest(
    db: AsyncSession, *, org_id: uuid.UUID, bot_id: uuid.UUID, user_id: uuid.UUID
) -> list[LatestDecisionOut]:
    views = await approval_service.list_approvals(
        db, org_id=org_id, user_id=user_id, status=None, bot_id=bot_id, limit=LATEST * 4
    )
    decided = [view for view in views if view.approval.status != "pending"]
    decided.sort(key=lambda view: as_utc(view.approval.decided_at or view.approval.created_at), reverse=True)
    return [
        LatestDecisionOut(
            approval_id=view.approval.id,
            thread_id=view.approval.thread_id,
            title=show_hidden(view.approval.title),
            summary=show_hidden(view.approval.summary),
            status=cast("ApprovalStatus", view.approval.status),
            note=view.approval.note,
            decided_by=view.decider,
            decided_at=view.approval.decided_at,
        )
        for view in decided[:LATEST]
    ]
