"""Earned trust (ADR 0041 §3): a bot asks to do one kind of action by itself once people approved
enough of them in a row without a change, and loses it when one was wrong.

What people decided is the record: it's read from the approvals and approval rules every time, never
copied. `promotions` holds only what they don't say: that the bot asked, the answer, and why something
was taken back (`models.promotion`).

- `decided`: after every decision, in its transaction. An approval may earn the question; a denial or a
  change takes the kind back.
- `lost_trust`: for anything else that finds an action wrong (a check of the work, an undo).
- `answer`: a person's yes, not yet or never. Yes saves an ordinary approval rule through
  `approval_rule_service`, so every fixed limit still holds. Nothing else here ever saves one.

What one person sees of it (approval cards, the bot's page) is `trust_record_service`.

Who may answer is who may save the rule by hand (ADR 0026 §5): someone in the approval's chat who may
decide it, so for a call through a member's own account, that member only. A kind of action includes its
account, so one person's approvals never earn anything on someone else's.

Lock order: the chat's event lock first, then promotions, as a run does. Callers own the transaction.
"""

import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal

from botdesk_plugin_sdk import show_hidden
from sqlalchemy import case, delete, null, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import Settings
from src.core.database import as_utc, utcnow
from src.core.errors import Conflict, Forbidden, NotFound
from src.models import (
    Approval,
    ApprovalRule,
    Message,
    Promotion,
    Run,
    Thread,
    ThreadParticipant,
    ToolExecution,
)
from src.models.promotion import LostReason, PromotionStatus
from src.plugins.registry import RegisteredTool, ToolRegistry
from src.runtime import approval_rules, trust
from src.runtime.approval_rules import Kind, RuleRefused
from src.runtime.policy import STAYS_INSIDE
from src.runtime.trust import Decision, Goal, Streak
from src.services import approval_rule_service, approval_service
from src.services.run_event_service import add_event, lock_chat
from src.services.thread_service import message_out

NOT_FOUND = "This question doesn't exist any more."
ANSWERED = "Someone already answered this."
CORRECTED = "One of these was changed or denied since, so it keeps asking."
MAY_NOT_ANSWER = "Only people in the chat this came from can answer it."

OWN_TOOLS_OF_LOCAL_AGENTS = "local.%"  # as `local_turn_service` names them; no rule covers them (ADR 0033)
HISTORY = 1000  # a bot's newest approvals that its record is worked out from
DETAIL_CHARS = 300
QUESTION_WAITS = timedelta(days=14)  # then an unanswered question makes room for the next one

Answer = Literal["yes", "not-yet", "never"]
# What each answer may change, and to what.
_ANSWERS: Mapping[Answer, tuple[tuple[PromotionStatus, ...], PromotionStatus]] = {
    "yes": (("offered", "lost"), "accepted"),
    "not-yet": (("offered", "never"), "not-yet"),
    "never": (("offered",), "never"),
}
# Chapters after which the streak starts over; a correction does so for every kind that names its call.
_CORRECTIONS: frozenset[str] = frozenset({"lost", "setback"})


def goal(settings: Settings) -> Goal:
    return Goal(approvals=settings.promotion_approvals, days=settings.promotion_days)


def kind_named(row: Promotion | ApprovalRule) -> Kind:
    """The kind of action a rule or a chapter is about."""
    return Kind(row.tool_name, row.command_prefix, row.connection_id)


# The record, from the approvals


@dataclass(frozen=True)
class History:
    """What people decided about a bot's actions (newest first) and its chapters (newest first)."""

    decisions: Sequence[Decision] = ()
    chapters: Sequence[Promotion] = ()

    def since(self, kind: Kind) -> datetime | None:
        """When this kind's streak last started over, if it did."""
        return max(
            (
                as_utc(chapter.settled_at)
                for chapter in self.chapters
                if chapter.settled_at is not None
                and (
                    (chapter.status == "not-yet" and kind_named(chapter) == kind)
                    or (chapter.status in _CORRECTIONS and approval_rules.includes(kind, kind_named(chapter)))
                )
            ),
            default=None,
        )

    def never(self, kind: Kind) -> Promotion | None:
        """A person's "never" for this kind, or for one that overlaps it (`npm` and `npm test`)."""
        return next(
            (
                chapter
                for chapter in self.chapters
                if chapter.status == "never"
                and (
                    approval_rules.includes(kind_named(chapter), kind)
                    or approval_rules.includes(kind, kind_named(chapter))
                )
            ),
            None,
        )

    def newest(self, kind: Kind) -> Promotion | None:
        return next((chapter for chapter in self.chapters if kind_named(chapter) == kind), None)

    def streak(self, tool: RegisteredTool, kind: Kind) -> Streak:
        return trust.streak(tool, kind, self.decisions, since=self.since(kind))


async def histories(db: AsyncSession, *, org_id: uuid.UUID, bot_ids: Collection[uuid.UUID]) -> dict[uuid.UUID, History]:
    """Each bot's history (two queries), without a local agent's own tools: they run on someone's computer."""
    if not bot_ids:
        return {}
    # Only a command tool's arguments say what kind of action it was; the others (whole emails) stay put.
    args = case((Approval.tool_name.in_(approval_rules.COMMAND_TOOLS), Approval.args), else_=null())
    rows = await db.execute(
        select(
            Approval.id,
            Approval.bot_id,
            Approval.thread_id,
            Approval.tool_name,
            args.label("args"),
            Approval.connection_id,
            Approval.status,
            Approval.risk,
            Approval.tainted,
            Approval.reason,
            Approval.decided_by,
            Approval.decided_at,
            Approval.note,
        )
        .where(
            Approval.org_id == org_id,
            Approval.bot_id.in_(bot_ids),
            Approval.status != "pending",
            Approval.decided_at.is_not(None),
            Approval.tool_name.not_like(OWN_TOOLS_OF_LOCAL_AGENTS),
        )
        .order_by(Approval.created_at.desc(), Approval.id.desc())
        .limit(HISTORY)
    )
    chapters = await db.scalars(
        select(Promotion)
        .where(Promotion.bot_id.in_(bot_ids))
        .order_by(Promotion.created_at.desc(), Promotion.id.desc())
    )
    decisions: dict[uuid.UUID, list[Decision]] = {bot_id: [] for bot_id in bot_ids}
    for row in rows:
        # Its call went through an account that no longer exists (the trace says `via=`), which must never
        # count as a call with no account.
        if row.connection_id is None and " · via=" in row.reason:
            continue
        decisions[row.bot_id].append(
            Decision(
                approval_id=row.id,
                thread_id=row.thread_id,
                tool_name=row.tool_name,
                args=row.args or {},
                connection_id=row.connection_id,
                status=row.status,
                risk=row.risk,
                tainted=row.tainted,
                decided_by=row.decided_by,
                decided_at=as_utc(row.decided_at),
                note=row.note,
            )
        )
    by_bot: dict[uuid.UUID, list[Promotion]] = {bot_id: [] for bot_id in bot_ids}
    for chapter in chapters:
        by_bot[chapter.bot_id].append(chapter)
    return {
        bot_id: History(sorted(decisions[bot_id], key=lambda d: d.decided_at, reverse=True), by_bot[bot_id])
        for bot_id in bot_ids
    }


# What a decision changes


async def decided(
    db: AsyncSession, approval: Approval, *, registry: ToolRegistry, goal: Goal, user_id: uuid.UUID, remembered: bool
) -> bool:
    """What a person's decision does to the bot's trust, in the decision's own transaction. True when
    something changed (the bot asked, or lost something). `remembered`: they ticked Always allow, which is
    a yes to an open question about the same thing, and outweighs their own edit."""
    if approval.status in ("denied", "edited") and not remembered:
        await lock_chat(db, approval.thread_id)
        corrected = await _correct(
            db,
            _Wrong(
                org_id=approval.org_id,
                bot_id=approval.bot_id,
                tool_name=approval.tool_name,
                args=approval.args,
                connection_id=approval.connection_id,
                thread_id=approval.thread_id,
                approval_id=approval.id,
                reason="denied" if approval.status == "denied" else "edited",
                detail=approval.note,
                user_id=user_id,
            ),
        )
        return corrected.changed
    if remembered:
        await lock_chat(db, approval.thread_id)
        return await _answered_by_always_allow(db, approval.bot_id, user_id)
    if approval.status == "approved":
        return await _ask_if_earned(db, approval, registry=registry, goal=goal)
    return False


async def _ask_if_earned(db: AsyncSession, approval: Approval, *, registry: ToolRegistry, goal: Goal) -> bool:
    """The bot's question, right after the approval that reached the streak: at most one open per bot, and
    only when saying yes would have spared the person this very approval."""
    tool = registry.get(approval.tool_name)
    kind = approval_rules.kind_of(approval.tool_name, approval.args, approval.connection_id)
    if tool is None or kind is None or not trust.earnable(tool, kind) or not may_be_saved(tool, kind):
        return False
    if not trust.counts(tool, approval.risk, tainted=approval.tainted):
        return False
    if not approval_rules.plain(approval.tool_name, approval.args):
        return False
    rules = await approval_rule_service.for_bot(db, approval.bot_id)
    if any(approval_rules.includes(rule, kind) for rule in rules):
        return False
    history = (await histories(db, org_id=approval.org_id, bot_ids=[approval.bot_id]))[approval.bot_id]
    open_one = next((chapter for chapter in history.chapters if chapter.status == "offered"), None)
    if (open_one is not None and not _left_unanswered(open_one)) or history.never(kind):
        return False
    streak = history.streak(tool, kind)
    if not goal.for_tool(tool).reached(streak):
        return False
    await lock_chat(db, approval.thread_id)
    try:
        async with db.begin_nested():
            if open_one is not None:
                await db.execute(
                    update(Promotion)
                    .where(Promotion.id == open_one.id, Promotion.status == "offered")
                    .values(status="withdrawn", settled_at=utcnow())
                )
            db.add(
                Promotion(
                    org_id=approval.org_id,
                    bot_id=approval.bot_id,
                    tool_name=kind.tool_name,
                    command_prefix=kind.command_prefix,
                    connection_id=kind.connection_id,
                    status="offered",
                    approvals=streak.approvals,
                    approved_by=streak.one_person,
                    approval_id=approval.id,
                    thread_id=approval.thread_id,
                )
            )
            await db.flush()
    except IntegrityError:  # someone else's approval, at the same moment, made it ask already
        return False
    return True


def _left_unanswered(question: Promotion) -> bool:
    """A question nobody will answer (its chat is gone, or they haven't for weeks: they may have left) must
    not keep the bot from asking anyone else."""
    return question.thread_id is None or as_utc(question.created_at) < utcnow() - QUESTION_WAITS


def may_be_saved(tool: RegisteredTool, kind: Kind) -> bool:
    """Whether a rule for this kind passes the fixed limits today."""
    try:
        approval_rules.saved_prefix(tool, approval_rules.example_args(kind), kind.command_prefix)
    except RuleRefused:
        return False
    return True


async def _answered_by_always_allow(db: AsyncSession, bot_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    """A rule that covers what the bot is asking about is a yes, wherever it was saved."""
    question = await db.scalar(
        select(Promotion).where(Promotion.bot_id == bot_id, Promotion.status == "offered").with_for_update()
    )
    if question is None:
        return False
    rules = await approval_rule_service.for_bot(db, bot_id)
    rule = next((rule for rule in rules if approval_rules.includes(rule, kind_named(question))), None)
    if rule is None:
        return False
    question.status, question.rule_id, question.settled_by, question.settled_at = "accepted", rule.id, user_id, utcnow()
    await db.flush()
    return True


@dataclass(frozen=True)
class _Wrong:
    """One call that turned out wrong, and how anyone knows."""

    org_id: uuid.UUID
    bot_id: uuid.UUID
    tool_name: str
    args: Mapping[str, Any]
    connection_id: uuid.UUID | None
    thread_id: uuid.UUID
    reason: LostReason
    detail: str | None
    user_id: uuid.UUID | None = None
    approval_id: uuid.UUID | None = None
    tool_execution_id: uuid.UUID | None = None


@dataclass(frozen=True)
class _Corrected:
    lost: list[Promotion]
    withdrew: bool

    @property
    def changed(self) -> bool:
        return self.withdrew or bool(self.lost)


async def _correct(db: AsyncSession, wrong: _Wrong) -> _Corrected:
    """Take back whatever let the bot do this by itself, and any open question about it.

    The bot's chapters for this tool are locked before its rules are read: a yes being saved at the same
    moment either finds its question withdrawn, or has saved its rule by the time this looks."""

    def names(kind: Kind) -> bool:
        return approval_rules.covers(kind, wrong.tool_name, wrong.args, wrong.connection_id)

    now = utcnow()
    open_ones = await db.scalars(
        select(Promotion)
        .where(
            Promotion.bot_id == wrong.bot_id,
            Promotion.tool_name == wrong.tool_name,
            Promotion.status.in_(("offered", "lost")),
        )
        .order_by(Promotion.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    withdrew = False
    for question in open_ones:
        if question.status == "offered" and names(kind_named(question)):
            question.status, question.settled_by, question.settled_at = "withdrawn", wrong.user_id, now
            withdrew = True
    allowed = {rule.id: rule for rule in await approval_rule_service.for_bot(db, wrong.bot_id) if names(rule)}
    removed = await db.scalars(delete(ApprovalRule).where(ApprovalRule.id.in_(allowed)).returning(ApprovalRule.id))
    lost = [_chapter(wrong, allowed[rule_id], "lost", now) for rule_id in removed]
    db.add_all(lost)
    await db.flush()
    return _Corrected(lost=lost, withdrew=withdrew)


def _chapter(wrong: _Wrong, kind: Kind, status: PromotionStatus, now: datetime) -> Promotion:
    return Promotion(
        org_id=wrong.org_id,
        bot_id=wrong.bot_id,
        tool_name=kind.tool_name,
        command_prefix=kind.command_prefix,
        connection_id=kind.connection_id,
        status=status,
        approval_id=wrong.approval_id,
        tool_execution_id=wrong.tool_execution_id,
        thread_id=wrong.thread_id,
        reason=wrong.reason,
        detail=show_hidden(wrong.detail)[:DETAIL_CHARS] if wrong.detail else None,
        settled_by=wrong.user_id,
        settled_at=now,
    )


async def lost_trust(
    db: AsyncSession,
    bot_id: uuid.UUID,
    *,
    tool_execution_id: uuid.UUID,
    reason: Literal["found-wrong", "undone"],
    detail: str | None = None,
    user_id: uuid.UUID | None = None,
) -> Promotion | None:
    """One of this bot's tool calls was wrong: a check of its work found so, or a person undid it
    (`user_id`). Whatever let it do that by itself is taken back at once, and it says so in the chat, in
    one line; a kind it was still earning starts over. Returns what it lost, if anything.

    In the caller's transaction (commit, then announce the chat). Safe to call again for the same call.
    `detail` is shown on the bot's page, never put in the chat: it may quote outside text, and the chat is
    what the bot reads next."""
    call = await db.get(ToolExecution, tool_execution_id)
    run = await db.get(Run, call.run_id) if call else None
    if call is None or run is None or run.bot_id != bot_id or call.risk in STAYS_INSIDE:
        return None
    await lock_chat(db, run.thread_id)
    known = await db.scalar(
        select(Promotion).where(Promotion.tool_execution_id == call.id).order_by(Promotion.created_at).limit(1)
    )
    if known is not None:
        return known if known.status == "lost" else None
    wrong = _Wrong(
        org_id=run.org_id,
        bot_id=bot_id,
        tool_name=call.tool_name,
        args=call.args,
        connection_id=call.connection_id,
        thread_id=run.thread_id,
        reason=reason,
        detail=detail,
        user_id=user_id,
        tool_execution_id=call.id,
    )
    corrected = await _correct(db, wrong)
    if corrected.lost:
        await _say_lost(db, corrected.lost[0])
        return corrected.lost[0]
    if kind := approval_rules.kind_of(call.tool_name, call.args, call.connection_id):
        db.add(_chapter(wrong, kind, "setback", utcnow()))
        await db.flush()
    return None


async def _say_lost(db: AsyncSession, lost: Promotion) -> None:
    """The bot's one line in the chat, for an action no approval card is there to say it under."""
    thread = await db.get(Thread, lost.thread_id)
    if thread is None:
        return
    title = await db.scalar(
        select(Approval.title)
        .where(Approval.bot_id == lost.bot_id, Approval.tool_name == lost.tool_name)
        .order_by(Approval.created_at.desc())
        .limit(1)
    )
    what = f"“{title or lost.tool_name}”"
    if lost.command_prefix:
        what = f"commands starting with `{lost.command_prefix}`"
    why = "a check found one that was wrong" if lost.reason == "found-wrong" else "you undid one"
    text = f"I'll ask first again for {what}, because {why}. You can give it back in my details."
    message = Message(
        org_id=lost.org_id,
        thread_id=thread.id,
        author_type="bot",
        author_id=lost.bot_id,
        parts=[{"type": "text", "text": text}],
        status="complete",
        created_at=utcnow(),
    )
    db.add(message)
    await db.flush()
    thread.last_message_at = message.created_at
    out = message_out(message).model_dump(mode="json", by_alias=True)
    add_event(db, org_id=lost.org_id, thread_id=thread.id, run_id=None, kind="message_saved", data={"message": out})
    add_trust_event(db, lost.org_id, thread.id, lost.bot_id, approval_id=None)


def add_trust_event(
    db: AsyncSession, org_id: uuid.UUID, thread_id: uuid.UUID, bot_id: uuid.UUID, *, approval_id: uuid.UUID | None
) -> None:
    """`trust_updated`: something changed about what the bot does by itself. It says only where to look:
    who may see a question depends on who asks."""
    data = {"botId": str(bot_id), "approvalId": str(approval_id) if approval_id else None}
    add_event(db, org_id=org_id, thread_id=thread_id, run_id=None, kind="trust_updated", data=data)


async def rule_removed(db: AsyncSession, rule: ApprovalRule, *, user_id: uuid.UUID) -> None:
    """A person had the bot ask again (`approval_rule_service.remove`): the streak starts over, so its next
    approval doesn't bring the question straight back, and the rule can be given back. A command on someone's
    computer (ADR 0056) is never earned, so there's nothing to start over."""
    if rule.desktop_id is not None:
        return
    thread_id = await db.scalar(select(Approval.thread_id).where(Approval.id == rule.approval_id))
    db.add(
        Promotion(
            org_id=rule.org_id,
            bot_id=rule.bot_id,
            tool_name=rule.tool_name,
            command_prefix=rule.command_prefix,
            connection_id=rule.connection_id,
            status="lost",
            reason="asked",
            approval_id=rule.approval_id,
            thread_id=thread_id,
            settled_by=user_id,
            settled_at=utcnow(),
        )
    )
    await db.flush()


# A person's answer


@dataclass(frozen=True)
class Answered:
    promotion: Promotion
    corrected: bool  # one was denied or changed meanwhile: the question closed, and the caller answers 409


async def answer(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    bot_id: uuid.UUID,
    user_id: uuid.UUID,
    promotion_id: uuid.UUID,
    answer: Answer,
    registry: ToolRegistry,
) -> Answered:
    """Answer the bot's question, give back what it lost ("yes"), or let go of a "never" ("not-yet").
    Once: the change is one conditional UPDATE, so of two people answering at the same moment one gets 409.
    Yes saves an approval rule with every fixed limit checked again now."""
    row = await db.scalar(
        select(Promotion).where(Promotion.id == promotion_id, Promotion.org_id == org_id, Promotion.bot_id == bot_id)
    )
    if row is None:
        raise NotFound(NOT_FOUND)
    if row.thread_id is None or not await _in_chat(db, row.thread_id, user_id):
        raise Forbidden(MAY_NOT_ANSWER)
    await approval_service.require_may_decide(db, row.connection_id, user_id)
    before, after = row.status, _ANSWERS[answer][1]
    if before not in _ANSWERS[answer][0]:
        raise Conflict(ANSWERED)
    kind = kind_named(row)
    if answer == "yes":
        tool = registry.get(kind.tool_name)
        if tool is None:
            raise Conflict(approval_service.TOOL_GONE)
        approval_rule_service.checked_prefix(tool, approval_rules.example_args(kind), kind.command_prefix)

    await lock_chat(db, row.thread_id)
    won = await db.execute(
        update(Promotion)
        .where(Promotion.id == row.id, Promotion.status == before)
        .values(status=after, settled_by=user_id, settled_at=utcnow())
        .returning(Promotion.id)
    )
    if won.first() is None:
        raise Conflict(ANSWERED)
    corrected = answer == "yes" and before == "offered" and await _corrected_since(db, row)
    if corrected:
        await db.execute(update(Promotion).where(Promotion.id == row.id).values(status="withdrawn"))
    elif answer == "yes":
        rule = await approval_rule_service.save(
            db, kind, org_id=org_id, bot_id=bot_id, approval_id=row.approval_id, user_id=user_id
        )
        await db.execute(update(Promotion).where(Promotion.id == row.id).values(rule_id=rule.id))
    add_trust_event(db, org_id, row.thread_id, bot_id, approval_id=row.approval_id)
    await db.refresh(row)
    return Answered(promotion=row, corrected=corrected)


async def _in_chat(db: AsyncSession, thread_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    return thread_id in await chats_of(db, user_id, [thread_id])


async def chats_of(db: AsyncSession, user_id: uuid.UUID, thread_ids: Collection[uuid.UUID]) -> set[uuid.UUID]:
    if not thread_ids:
        return set()
    return set(
        await db.scalars(
            select(ThreadParticipant.thread_id).where(
                ThreadParticipant.thread_id.in_(thread_ids),
                ThreadParticipant.participant_type == "user",
                ThreadParticipant.participant_id == user_id,
            )
        )
    )


async def _corrected_since(db: AsyncSession, question: Promotion) -> bool:
    """Whether one of these was denied or changed after the bot asked: the decision normally withdraws the
    question itself, but one saved at the same moment as the question couldn't see it."""
    rows = await db.execute(
        select(Approval.args, Approval.connection_id).where(
            Approval.bot_id == question.bot_id,
            Approval.tool_name == question.tool_name,
            Approval.status.in_(("denied", "edited")),
            Approval.decided_at >= question.created_at - timedelta(minutes=1),
            Approval.id != question.approval_id,
        )
    )
    kind = kind_named(question)
    return any(approval_rules.covers(kind, question.tool_name, args, account) for args, account in rows)
