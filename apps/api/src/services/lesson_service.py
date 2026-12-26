"""Lessons (ADR 0062): what a person taught a bot by correcting it, one sentence each.

BotDesk suggests one after a run in which somebody corrected the bot (`lesson_signals`, `runtime.lesson_writer`), on
a card in the chat. Nothing is learned without a yes, and only the person who corrected the bot gives it, to words
they read there. They choose for whom:

- **their own chats** with the bot (`for_user_id`): theirs alone. Nobody else sees, changes or is touched by it.
- **everyone**: only who may change the bot's instructions, which reach everyone too. Those people may change or
  remove it later, whoever taught it, and the bot's page says who did.

A kept lesson is in every prompt the bot reads in those chats, so there's little room (`runtime.lessons`). Everyone's
and any one person's together always fit: a yes that wouldn't is refused with `FULL`, and the card asks which lesson
makes way. So what the bot's page lists is what the bot reads, all of it.

Lock order: the chat's event lock first, then the bot's row, which every change of its lessons waits for.
"""

import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import ColumnElement, Select, and_, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.errors import BadRequest, Conflict, Forbidden, NotFound
from src.models import Bot, Lesson, Message, Thread
from src.models.lesson import LessonStatus
from src.runtime import lessons
from src.runtime.lessons import Room, Taught
from src.services import thread_service
from src.services.run_event_service import add_event, lock_chat

LESSON_PART = "lesson"
LESSON_UPDATED = "lesson_updated"
A_DAY = timedelta(hours=24)
MOST_SUGGESTIONS_A_DAY = 3  # per bot
SHOWN_IN_CHAT = 200
PUT_BACK_FOR = timedelta(days=30)  # how long the bot's page still shows a lesson that was removed
SHOWN_GONE = 20

FULL = "lessons_full"  # the error's code: the web then asks which lesson makes way
NO_ROOM = "This bot has no room for another lesson. Choose one it can drop."
NOT_FOUND = "This lesson doesn't exist any more."
ANSWERED = "This was already answered."
ONLY_WHO_CORRECTED = "Only the person who corrected the bot can answer this."
NOT_FOR_EVERYONE = "You can't change how this bot works for everyone. Keep it for your own chats instead."
EMPTY = "Write what the bot should do."

# The card's: BotDesk is done looking, and somebody was asked.
ASKED: tuple[LessonStatus, ...] = ("suggested", "kept", "declined", "replaced", "removed")


@dataclass(frozen=True)
class Person:
    """Who is asking, as far as lessons care."""

    id: uuid.UUID
    org_id: uuid.UUID
    teaches_everyone: bool  # they may change what the bot does for everyone (`bot_service.may_instruct`)


# What a bot works by


def _applies_to(member_id: uuid.UUID | None) -> ColumnElement[bool]:
    return or_(Lesson.for_user_id.is_(None), Lesson.for_user_id == member_id)


def _kept(bot_id: uuid.UUID) -> Select[Lesson]:
    return select(Lesson).where(Lesson.bot_id == bot_id, Lesson.status == "kept")


async def kept_for(db: AsyncSession, bot_id: uuid.UUID, member_id: uuid.UUID | None) -> list[Lesson]:
    """What the bot works by in this member's own chats (None: in a group): everyone's first, then theirs,
    the oldest first, so that a new one changes only the end of what the bot reads."""
    rows = await db.scalars(
        _kept(bot_id)
        .where(_applies_to(member_id))
        .order_by(Lesson.for_user_id.is_not(None), Lesson.answered_at, Lesson.id)
    )
    return list(rows)


async def taught(db: AsyncSession, bot_id: uuid.UUID, member_id: uuid.UUID | None) -> Taught:
    """The same as sentences, for a run's prompt."""
    kept = await kept_for(db, bot_id, member_id)
    return Taught(
        everyone=[lesson.text for lesson in kept if lesson.for_user_id is None],
        own=[lesson.text for lesson in kept if lesson.for_user_id is not None],
    )


async def turned_down(db: AsyncSession, bot_id: uuid.UUID, person_id: uuid.UUID) -> list[str]:
    """What this person said no to, or hasn't answered yet: not suggested to them again."""
    rows = await db.scalars(
        select(Lesson.text).where(
            Lesson.bot_id == bot_id, Lesson.taught_by == person_id, Lesson.status.in_(("declined", "suggested"))
        )
    )
    return list(rows)


async def suggestions_left(db: AsyncSession, bot_id: uuid.UUID, now: datetime) -> int:
    asked = await db.scalar(
        select(func.count())
        .select_from(Lesson)
        .where(Lesson.bot_id == bot_id, Lesson.status.in_(ASKED), Lesson.created_at > now - A_DAY)
    )
    return max(0, MOST_SUGGESTIONS_A_DAY - (asked or 0))


# Asking


async def of_run(db: AsyncSession, run_id: uuid.UUID) -> Lesson | None:
    """BotDesk's one look at this run, if it was begun."""
    return await db.scalar(select(Lesson).where(Lesson.run_id == run_id))


async def hold(db: AsyncSession, lesson_id: uuid.UUID) -> Lesson | None:
    """The lesson, with its bot's lessons held still. None: it went meanwhile (its person left)."""
    lesson = await db.get(Lesson, lesson_id)
    if lesson is not None:
        await _lock(db, lesson)
    return lesson


async def suggest(db: AsyncSession, lesson: Lesson, *, text: str, replaces: Lesson | None = None) -> None:
    """Ask on a card in the chat. In a DM it's for that person's chats unless they choose otherwise; in a group it
    would do nothing there, so it's for everyone. The caller commits, and announces the chat."""
    thread = await db.get(Thread, lesson.thread_id) if lesson.thread_id else None
    person_id = lesson.taught_by
    if thread is None or person_id is None or not await thread_service.can_follow(db, thread.id, person_id):
        lesson.status = "nothing"  # the chat was deleted meanwhile, or they left it: there's nobody to ask
        return
    await lock_chat(db, thread.id)
    lesson.text = lessons.tidy(text)
    lesson.replaces_id = replaces.id if replaces else None
    lesson.for_user_id = person_id if thread.kind == "dm" else None
    lesson.status = "suggested"
    message = Message(
        org_id=thread.org_id,
        thread_id=thread.id,
        author_type="system",
        author_id=None,  # so no bot reads it as something said in the chat
        parts=[
            thread_service.text_part(f"Should I always do it like this? {lesson.text}"),
            {"type": LESSON_PART, "lessonId": str(lesson.id)},
        ],
        status="complete",
    )
    db.add(message)
    await db.flush()
    thread.last_message_at = message.created_at
    out = thread_service.message_out(message).model_dump(mode="json", by_alias=True)
    add_event(db, org_id=thread.org_id, thread_id=thread.id, run_id=None, kind="message_saved", data={"message": out})


# Answering, changing, removing


async def remember(
    db: AsyncSession,
    lesson: Lesson,
    person: Person,
    *,
    now: datetime,
    text: str | None = None,
    for_everyone: bool | None = None,
    drop: Collection[uuid.UUID] = (),
) -> None:
    """The yes: from its next task on the bot works this way. Also for one that was turned down or removed, so a
    no and a removal can be taken back. `drop`: kept lessons that make way for it."""
    await _lock(db, lesson)
    if lesson.status in ("suggested", "declined"):
        _only_who_corrected(lesson, person)
    elif lesson.status in ("removed", "replaced"):
        _may_change(lesson, person)
    else:
        raise Conflict(ANSWERED)
    everyone = lesson.for_user_id is None if for_everyone is None else for_everyone
    if everyone and not person.teaches_everyone:
        raise Forbidden(NOT_FOR_EVERYONE)
    if text is not None:
        lesson.text = _words(text)
    lesson.for_user_id = None if everyone else person.id
    makes_way = [await _kept_here(db, lesson, each) for each in drop]
    if (old := await _replaced_by(db, lesson)) is not None:
        _retire(old, "replaced", person, now)
    for each in makes_way:
        _may_change(each, person)
        _retire(each, "removed", person, now)
    lesson.status, lesson.answered_at = "kept", now
    lesson.changed_by = lesson.changed_at = lesson.slipped_at = None
    await _require_room(db, lesson)
    _tell(db, lesson)


async def just_once(db: AsyncSession, lesson: Lesson, person: Person, *, now: datetime) -> None:
    await _lock(db, lesson)
    _only_who_corrected(lesson, person)
    if lesson.status != "suggested":
        raise Conflict(ANSWERED)
    lesson.status, lesson.answered_at = "declined", now
    _tell(db, lesson)


async def reword(db: AsyncSession, lesson: Lesson, person: Person, *, text: str, now: datetime) -> None:
    """Other words for a kept lesson. One that didn't stick gets a fresh start with them."""
    await _lock(db, lesson)
    _kept_and_theirs(lesson, person)
    lesson.text = _words(text)
    lesson.changed_by, lesson.changed_at, lesson.slipped_at = person.id, now, None
    await _require_room(db, lesson)
    _tell(db, lesson)


async def remove(db: AsyncSession, lesson: Lesson, person: Person, *, now: datetime) -> None:
    """The bot stops working this way from its next task on. The row stays, so that it can be put back."""
    await _lock(db, lesson)
    _kept_and_theirs(lesson, person)
    _retire(lesson, "removed", person, now)
    _tell(db, lesson)


async def didnt_stick(db: AsyncSession, lesson_id: uuid.UUID, *, now: datetime) -> None:
    """The bot was corrected for this again, though it knew better."""
    await db.execute(
        update(Lesson)
        .where(Lesson.id == lesson_id, Lesson.status == "kept", Lesson.slipped_at.is_(None))
        .values(slipped_at=now)
    )


async def member_left(db: AsyncSession, *, org_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """What they taught bots for their own chats goes with them, and so do questions only they could answer.
    What they taught for everyone stays."""
    unanswered = and_(Lesson.taught_by == user_id, Lesson.status.in_(("writing", "suggested", "declined")))
    await db.execute(delete(Lesson).where(Lesson.org_id == org_id, or_(Lesson.for_user_id == user_id, unanswered)))


async def get_for(db: AsyncSession, person: Person, lesson_id: uuid.UUID) -> Lesson:
    """The lesson, unless it's another member's own."""
    lesson = await db.get(Lesson, lesson_id)
    if lesson is None or lesson.org_id != person.org_id or lesson.for_user_id not in (None, person.id):
        raise NotFound(NOT_FOUND)
    if lesson.status not in ASKED:
        raise NotFound(NOT_FOUND)
    return lesson


async def in_chat(db: AsyncSession, person: Person, thread_id: uuid.UUID) -> list[Lesson]:
    """What the chat's cards show, the newest first. 404 for someone who isn't in it."""
    await thread_service.get_thread(db, org_id=person.org_id, user_id=person.id, thread_id=thread_id)
    rows = await db.scalars(
        select(Lesson)
        .where(Lesson.thread_id == thread_id, Lesson.status.in_(ASKED))
        .order_by(Lesson.created_at.desc(), Lesson.id)
        .limit(SHOWN_IN_CHAT)
    )
    return list(rows)


async def on_page(
    db: AsyncSession, person: Person, bot_id: uuid.UUID, now: datetime
) -> tuple[list[Lesson], list[Lesson]]:
    """What the bot works by in this member's chats, as it reads them, and what it stopped working by in the last
    30 days (the newest first): each can be put back."""
    gone = await db.scalars(
        select(Lesson)
        .where(Lesson.bot_id == bot_id, Lesson.status.in_(("removed", "replaced")), _applies_to(person.id))
        .where(Lesson.changed_at > now - PUT_BACK_FOR)
        .order_by(Lesson.changed_at.desc(), Lesson.id)
        .limit(SHOWN_GONE)
    )
    return await kept_for(db, bot_id, person.id), list(gone)


async def by_ids(db: AsyncSession, ids: Collection[uuid.UUID | None]) -> dict[uuid.UUID, Lesson]:
    wanted = {each for each in ids if each is not None}
    if not wanted:
        return {}
    return {row.id: row for row in await db.scalars(select(Lesson).where(Lesson.id.in_(wanted)))}


async def _lock(db: AsyncSession, lesson: Lesson) -> None:
    """One change of a bot's lessons at a time: how much room is left is counted, not stored."""
    if lesson.thread_id is not None:
        await lock_chat(db, lesson.thread_id)
    # Not FOR UPDATE: a run of the bot that's starting points at its row, and needn't wait for this.
    await db.execute(select(Bot.id).where(Bot.id == lesson.bot_id).with_for_update(key_share=True))
    await db.refresh(lesson)


def _only_who_corrected(lesson: Lesson, person: Person) -> None:
    if lesson.taught_by != person.id:
        raise Forbidden(ONLY_WHO_CORRECTED)


def _may_change(lesson: Lesson, person: Person) -> None:
    if lesson.for_user_id is None and not person.teaches_everyone:
        raise Forbidden(NOT_FOR_EVERYONE)
    if lesson.for_user_id not in (None, person.id):
        raise NotFound(NOT_FOUND)


def _kept_and_theirs(lesson: Lesson, person: Person) -> None:
    _may_change(lesson, person)
    if lesson.status != "kept":
        raise Conflict(NOT_FOUND)


def _retire(lesson: Lesson, status: LessonStatus, person: Person, now: datetime) -> None:
    lesson.status, lesson.changed_by, lesson.changed_at = status, person.id, now


def _words(text: str) -> str:
    if not (words := lessons.tidy(text)):
        raise BadRequest(EMPTY)
    return words


async def _kept_here(db: AsyncSession, lesson: Lesson, other_id: uuid.UUID) -> Lesson:
    other = await db.get(Lesson, other_id)
    if other is None or other.bot_id != lesson.bot_id or other.status != "kept":
        raise NotFound(NOT_FOUND)
    return other


async def _replaced_by(db: AsyncSession, lesson: Lesson) -> Lesson | None:
    """The kept lesson it takes the place of. Someone's own lesson never takes away everyone's: in their chats
    both are read, and their own counts."""
    old = await db.get(Lesson, lesson.replaces_id) if lesson.replaces_id else None
    if old is None or old.status != "kept":
        return None
    theirs = lesson.for_user_id is None or old.for_user_id == lesson.for_user_id
    return old if theirs else None


async def _require_room(db: AsyncSession, lesson: Lesson) -> None:
    """Whether what everyone reads and what any one person reads on top still fits, this one included."""
    await db.flush()
    rows = await db.execute(
        select(Lesson.for_user_id, func.count(), func.sum(func.length(Lesson.text)))
        .where(Lesson.bot_id == lesson.bot_id, Lesson.status == "kept")
        .group_by(Lesson.for_user_id)
    )
    taken = {for_user: (count, int(characters or 0)) for for_user, count, characters in rows}
    shared = taken.pop(None, (0, 0))
    own = taken.values() if lesson.for_user_id is None else [taken.get(lesson.for_user_id, (0, 0))]
    room = Room(
        lessons=shared[0] + max((count for count, _ in own), default=0),
        characters=shared[1] + max((characters for _, characters in own), default=0),
    )
    if not room.fits([]):
        raise Conflict(NO_ROOM, code=FULL)


def room_of(kept: Sequence[Lesson]) -> Room:
    return Room(len(kept), sum(len(lesson.text) for lesson in kept))


def _tell(db: AsyncSession, lesson: Lesson) -> None:
    """Whoever has the chat open asks again how it stands: what each of them may see differs."""
    if lesson.thread_id is None:
        return
    data = {"lessonId": str(lesson.id), "botId": str(lesson.bot_id)}
    add_event(db, org_id=lesson.org_id, thread_id=lesson.thread_id, run_id=None, kind=LESSON_UPDATED, data=data)
