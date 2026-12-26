"""When a person keeps asking their bot for the same thing at the same time (ADR 0065), read from the messages that are
there anyway. No model decides this, and nothing is spent: one look at what they wrote in that chat lately, at the end
of a run that a message of theirs started. Only what they typed themselves is read, so no text of a bot, a page or an
email becomes a routine."""

import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import as_utc
from src.core.time_zones import time_zone
from src.models import Bot, Message, Run, Thread, ToolExecution, User
from src.runtime.rhythm import Asked, rhythm
from src.runtime.same_request import same_request, stands_alone

LOOKS_BACK = timedelta(days=35)
MOST_MESSAGES = 300
QUIET_BEFORE = timedelta(minutes=30)  # nobody wrote for so long: their message began something new
LEAST_BEGINNINGS = 2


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
    run_ids: frozenset[uuid.UUID]  # the runs that did it


async def habit(
    db: AsyncSession, run_id: uuid.UUID, *, thread_id: uuid.UUID, person_id: uuid.UUID, now: datetime
) -> Habit | None:
    """The habit that the message this run answered is part of, if there's one to speak of."""
    rows = await _lately(db, thread_id, person_id, since=now - LOOKS_BACK)
    last = next((at for at, row in enumerate(rows) if row.run_id == run_id), None)
    if last is None:
        return None
    this = rows[last]
    zone, words, called = time_zone(this.timezone), _only_words(this.parts), (this.bot_name, this.bot_handle)
    if zone is None or words is None or not stands_alone(words, called=called):
        return None
    alike = [row for row in rows[: last + 1] if _is_the_same(row.parts, words, called)]
    seen = rhythm([Asked(as_utc(row.created_at), went_well=_went_well(row)) for row in alike], zone)
    if seen is None:
        return None
    times = [each.at.astimezone(UTC) for each in seen.times]
    runs = frozenset(row.run_id for row in alike if as_utc(row.created_at) >= times[0])
    if await _beginnings(db, thread_id, times) < LEAST_BEGINNINGS or await _any_undone(db, runs):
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


async def _lately(db: AsyncSession, thread_id: uuid.UUID, person_id: uuid.UUID, *, since: datetime) -> list[Any]:
    """What they wrote in their own chat with the bot, each with the last run that answered it, the oldest first.
    Nothing for a group. A message another run read along (`Run.taken_by_run_id`) isn't a time of its own."""
    answers = and_(
        Run.thread_id == thread_id,
        Run.trigger_message_id == Message.id,
        Run.bot_id == Thread.bot_id,
        Run.taken_by_run_id.is_(None),
    )
    found = await db.execute(
        select(
            Message.id,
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
        .where(Message.thread_id == thread_id, Message.created_at > since, Thread.kind == "dm")
        .where(Message.author_type == "user", Message.author_id == person_id)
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


def _is_the_same(parts: Sequence[dict[str, Any]], words: str, called: Collection[str]) -> bool:
    theirs = _only_words(parts)
    return theirs is not None and same_request(theirs, words, called=called)


def _went_well(row: Any) -> bool:
    return row.status == "succeeded" and row.error_code is None  # else it stopped at a limit, with what it had


async def _beginnings(db: AsyncSession, thread_id: uuid.UUID, times: Sequence[datetime]) -> int:
    """How many of these messages began something new, rather than being one more word in a conversation."""
    just_before = [and_(Message.created_at >= at - QUIET_BEFORE, Message.created_at < at) for at in times]
    said = await db.scalars(
        select(Message.created_at).where(
            Message.thread_id == thread_id, Message.author_type != "system", or_(*just_before)
        )
    )
    moments = [as_utc(each) for each in said]
    return sum(not any(at - QUIET_BEFORE <= each < at for each in moments) for at in times)


async def _any_undone(db: AsyncSession, run_ids: Collection[uuid.UUID]) -> bool:
    """Whether a person undid something of what these runs, or the teammates they asked, did."""
    undone = await db.scalar(
        select(ToolExecution.id)
        .join(Run, Run.id == ToolExecution.run_id)
        .where(or_(Run.id.in_(run_ids), Run.parent_run_id.in_(run_ids)), ToolExecution.undo_state == "undone")
        .limit(1)
    )
    return undone is not None
