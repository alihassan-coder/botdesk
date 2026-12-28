"""When a person keeps asking their bot for the same thing at the same time (ADR 0065), read from the messages that are
there anyway. No model decides this, and nothing is spent: one look at their message at the end of the run it started,
and only when it could be one, at what they wrote in that chat lately. Only what they typed themselves is read, so no
text of a bot, a page or an email becomes a routine.

An offer that's missed costs nothing, a wrong one costs trust: when in doubt there's none."""

import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Select, Text, and_, cast, exists, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from src.core.database import as_utc
from src.core.time_zones import time_zone
from src.models import Approval, Bot, Message, Offer, Run, Thread, ToolExecution, User
from src.runtime.policy import STAYS_INSIDE
from src.runtime.rhythm import Asked, rhythm
from src.runtime.same_request import MOST_CHARACTERS, asks_for, gives_something_away, stands_alone

LOOKS_BACK = timedelta(days=35)
MOST_MESSAGES = 300
QUIET_BEFORE = timedelta(minutes=30)  # nobody wrote for so long: their message began something new
LEAST_BEGINNINGS = 2
ALONE = timedelta(hours=8)  # and for so long: no draft from this morning that their message could be about
BEFORE_THE_FIRST = timedelta(days=1)  # so far back a draft could be what they meant the first time
# A message as the database keeps it, where one character may take twelve: a longer one is no short request.
MOST_KEPT = 12 * MOST_CHARACTERS + 100


@dataclass(frozen=True)
class Habit:
    """What one person keeps asking one bot for."""

    org_id: uuid.UUID
    person_id: uuid.UUID
    bot_id: uuid.UUID
    thread_id: uuid.UUID
    called: tuple[str, ...]  # what the bot goes by
    words: str  # their last message, as they wrote it
    times: tuple[datetime, ...]  # the oldest first
    cron: str
    timezone: str
    run_ids: frozenset[uuid.UUID]  # the runs that did it, and those of the teammates they asked


async def habit(
    db: AsyncSession, run_id: uuid.UUID, *, thread_id: uuid.UUID, person_id: uuid.UUID, now: datetime
) -> Habit | None:
    """The habit that the message this run answered is part of, if there's one to speak of."""
    this = await _this(db, run_id)
    if this is None or (this.thread_id, this.author_id) != (thread_id, person_id):
        return None
    zone, words, called = time_zone(this.timezone), _only_words(this.parts), (this.bot_name, this.bot_handle)
    if zone is None or words is None or not stands_alone(words, called=called):
        return None
    rows = await _lately(db, this, since=now - LOOKS_BACK)
    if not any(row.run_id == run_id for row in rows):
        return None  # tried again since
    is_the_same = asks_for(words, called=called)
    alike = [row for row in rows if (theirs := _only_words(row.parts)) and is_the_same(theirs)]
    seen = rhythm([Asked(as_utc(row.created_at), went_well=_went_well(row)) for row in alike], zone)
    if seen is None:
        return None
    times = [each.at.astimezone(UTC) for each in seen.times]
    if not await _worked_alone(db, thread_id, times) or await _it_wrote_by_itself(db, thread_id, times):
        return None
    runs = await _all_runs(db, [row.id for row in alike if as_utc(row.created_at) >= times[0]])
    if await _any_refused(db, runs):
        return None
    could_send_a_draft = gives_something_away(words, called=called) or await _acted_outside(db, runs)
    if could_send_a_draft and await _wrote_something_else(db, thread_id, alike, times):
        return None
    return Habit(
        org_id=this.org_id,
        person_id=person_id,
        bot_id=this.bot_id,
        thread_id=thread_id,
        called=called,
        words=words,
        times=tuple(times),
        cron=seen.cron,
        timezone=this.timezone,
        run_ids=runs,
    )


def _in_their_own_chat() -> Select[Any]:
    """What people wrote in their own chats with a bot, each with a run that answered it. Nothing of a group, nor of a
    chat that began in Slack, where nobody sees a card (ADR 0063). A message another run read along
    (`Run.taken_by_run_id`) isn't a time of its own."""
    answers = and_(
        Run.thread_id == Message.thread_id,
        Run.trigger_message_id == Message.id,
        Run.bot_id == Thread.bot_id,
        Run.taken_by_run_id.is_(None),
    )
    return (
        select(
            Message.id,
            Message.thread_id,
            Message.author_id,
            Message.created_at,
            Message.parts,
            Run.id.label("run_id"),
            Run.status,
            Run.error_code,
            User.timezone,
            Thread.org_id,
            Thread.bot_id,
            Bot.name.label("bot_name"),
            Bot.handle.label("bot_handle"),
        )
        .join(Thread, Thread.id == Message.thread_id)
        .join(Bot, Bot.id == Thread.bot_id)
        .join(User, User.id == Message.author_id)
        .join(Run, answers)
        .where(Thread.kind == "dm", Thread.began_in.is_(None), Message.author_type == "user")
    )


async def _this(db: AsyncSession, run_id: uuid.UUID) -> Any:
    return (await db.execute(_in_their_own_chat().where(Run.id == run_id))).first()


async def _lately(db: AsyncSession, this: Any, *, since: datetime) -> list[Any]:
    """What they wrote in this chat up to `this`, each with the last run that answered it, the oldest first. A long
    text somebody pasted isn't even read."""
    found = await db.execute(
        _in_their_own_chat()
        .where(Message.thread_id == this.thread_id, Message.author_id == this.author_id)
        .where(Message.created_at > since, Message.created_at <= this.created_at)
        .where(func.length(cast(Message.parts, Text)) <= MOST_KEPT)
        .order_by(Message.created_at.desc(), Message.id.desc(), Run.created_at.desc())
        .limit(MOST_MESSAGES)
    )
    newest = {row.id: row for row in reversed(found.all())}  # tried again: the last run is the one that counts
    return list(newest.values())


def _only_words(parts: Sequence[dict[str, Any]]) -> str | None:
    """What they wrote, when that's all there is: a file or a command isn't there the next time."""
    if len(parts) != 1 or parts[0].get("type") != "text":
        return None
    return str(parts[0].get("text", "")) or None


def _went_well(row: Any) -> bool:
    return row.status == "succeeded" and row.error_code is None  # else it stopped at a limit, with what it had


async def _worked_alone(db: AsyncSession, thread_id: uuid.UUID, times: Sequence[datetime]) -> bool:
    """Whether most of these messages began something new, rather than being one more word in a conversation, and one
    of them came after hours of silence: that time the words did it with nothing above them."""
    just_before = [and_(Message.created_at > at - ALONE, Message.created_at < at) for at in times]
    said = await db.scalars(
        select(Message.created_at).where(
            Message.thread_id == thread_id, Message.author_type != "system", or_(*just_before)
        )
    )
    moments = [as_utc(each) for each in said]
    silences = [min((at - each for each in moments if each < at), default=ALONE) for at in times]
    return sum(each > QUIET_BEFORE for each in silences) >= LEAST_BEGINNINGS and max(silences) >= ALONE


async def _it_wrote_by_itself(db: AsyncSession, thread_id: uuid.UUID, times: Sequence[datetime]) -> bool:
    """Whether the bot wrote something nobody asked for just then (a routine, a follow-up, an event) between one of
    these messages and the one they wrote before it. Their words may be about that: "Send the newsletter", once they
    read the draft. By itself the bot would send one that nobody read."""
    trigger, above, above_trigger = aliased(Message), aliased(Run), aliased(Message)
    they_asked = exists(
        select(Run.id)
        .outerjoin(trigger, trigger.id == Run.trigger_message_id)
        .outerjoin(above, above.id == Run.parent_run_id)
        .outerjoin(above_trigger, above_trigger.id == above.trigger_message_id)
        .where(
            Run.thread_id == thread_id,
            # Its answer, or where it asked a teammate, whose answer that one is.
            or_(Run.reply_message_id == Message.id, Run.trigger_message_id == Message.id),
            or_(trigger.author_type == "user", above_trigger.author_type == "user"),
        )
        .correlate(Message)
    )
    started_a_run = exists(select(Run.id).where(Run.trigger_message_id == Message.id).correlate(Message))
    before = aliased(Message)
    in_between = []
    for at in times:
        theirs = select(func.max(before.created_at)).where(
            before.thread_id == thread_id, before.author_type == "user", before.created_at < at
        )
        since = func.coalesce(theirs.scalar_subquery(), literal(at - LOOKS_BACK, Message.created_at.type))
        in_between.append(and_(Message.created_at < at, Message.created_at > since))
    found = await db.scalar(
        select(Message.id)
        .where(Message.thread_id == thread_id, or_(*in_between))
        .where(
            or_(
                and_(Message.author_type == "bot", ~they_asked),
                and_(Message.author_type == "system", started_a_run),
            )
        )
        .limit(1)
    )
    return found is not None


async def _acted_outside(db: AsyncSession, run_ids: Collection[uuid.UUID]) -> bool:
    """Whether these runs sent or changed something outside BotDesk, or wanted to."""
    acted = select(ToolExecution.id).where(
        ToolExecution.run_id.in_(run_ids), ToolExecution.risk.not_in([*STAYS_INSIDE])
    )
    return await db.scalar(acted.limit(1)) is not None


async def _wrote_something_else(
    db: AsyncSession, thread_id: uuid.UUID, alike: Sequence[Any], times: Sequence[datetime]
) -> bool:
    """Whether the bot wrote anything but its answers to these words since they last said them (before the first time:
    in the day before), by itself or because they asked. A routine drafts at five, they say good night, and in the
    morning "Send our newsletter" is about that draft. Asked only of what goes out: it would go out unread."""
    said_at, since_then = [as_utc(row.created_at) for row in alike], []
    for at in times:
        said_before = max((each for each in said_at if each < at), default=at - BEFORE_THE_FIRST)
        since = said_before if at != times[0] else max(said_before, at - BEFORE_THE_FIRST)
        since_then.append(and_(Message.created_at > since, Message.created_at < at))
    answers = await _all_runs(db, [row.id for row in alike])
    one_of_them = exists(
        select(Run.id)
        # Its answer, or where it asked a teammate.
        .where(Run.id.in_(answers), or_(Run.reply_message_id == Message.id, Run.trigger_message_id == Message.id))
        .correlate(Message)
    )
    found = await db.scalar(
        select(Message.id)
        .where(Message.thread_id == thread_id, Message.author_type == "bot", or_(*since_then), ~one_of_them)
        .limit(1)
    )
    return found is not None


async def teammates_in(db: AsyncSession, offer: Offer) -> frozenset[uuid.UUID]:
    """The other bots that worked on what an offer is about, the times it was asked for."""
    asked = await db.scalars(
        select(Message.id).where(
            Message.thread_id == offer.thread_id,
            Message.author_id == offer.user_id,
            Message.created_at.in_([datetime.fromisoformat(at) for at in offer.asked_at]),
        )
    )
    runs = await _all_runs(db, asked.all())
    return frozenset(await db.scalars(select(Run.bot_id).where(Run.id.in_(runs)))) - {offer.bot_id}


async def _all_runs(db: AsyncSession, message_ids: Collection[uuid.UUID]) -> frozenset[uuid.UUID]:
    """The runs that worked on these messages, also those that failed at first, with the teammates they asked."""
    found = set(await db.scalars(select(Run.id).where(Run.trigger_message_id.in_(message_ids))))
    last = found
    while last:
        last = set(await db.scalars(select(Run.id).where(Run.parent_run_id.in_(last)))) - found
        found |= last
    return frozenset(found)


async def _any_refused(db: AsyncSession, run_ids: Collection[uuid.UUID]) -> bool:
    """Whether a person said no to something these runs wanted to do, or undid something they did."""
    undone = select(ToolExecution.id).where(ToolExecution.run_id.in_(run_ids), ToolExecution.undo_state == "undone")
    denied = select(Approval.id).where(Approval.run_id.in_(run_ids), Approval.status == "denied")
    return any([await db.scalar(each.limit(1)) is not None for each in (undone, denied)])
