"""Handles what bots are taught (ADR 0062): the card in the chat, and the list on a bot's page."""

import uuid
from collections.abc import Sequence

from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import Access
from src.core.database import utcnow
from src.models import Lesson
from src.runtime.lessons import MOST_LESSON_CHARS, MOST_LESSONS
from src.runtime.runner import RunManager
from src.schemas.lesson import (
    BotLessonsOut,
    LessonAnswerIn,
    LessonOut,
    LessonPatchIn,
    LessonPeriodOut,
    LessonRoomOut,
    ReplacedLessonOut,
)
from src.services import bot_service, lesson_numbers, lesson_service
from src.services.lesson_service import Person


async def in_chat(db: AsyncSession, access: Access, thread_id: uuid.UUID) -> list[LessonOut]:
    person = _person(access)
    return await _outs(db, await lesson_service.in_chat(db, person, thread_id), person)


async def of_bot(db: AsyncSession, access: Access, bot_id: uuid.UUID) -> BotLessonsOut:
    await bot_service.get_bot(db, access.org.id, bot_id)
    person = _person(access)
    kept, gone = await lesson_service.on_page(db, person, bot_id, utcnow())
    taken = lesson_service.room_of(kept)
    before, lately = await lesson_numbers.months(db, bot_id, utcnow())
    return BotLessonsOut(
        kept=await _outs(db, kept, person),
        gone=await _outs(db, gone, person),
        room=LessonRoomOut(
            lessons=taken.lessons,
            most_lessons=MOST_LESSONS,
            characters=taken.characters,
            most_characters=MOST_LESSON_CHARS,
        ),
        before=LessonPeriodOut.model_validate(before) if before else None,
        now=LessonPeriodOut.model_validate(lately) if lately else None,
    )


async def answer(
    db: AsyncSession, access: Access, runs: RunManager, lesson_id: uuid.UUID, body: LessonAnswerIn
) -> LessonOut:
    person = _person(access)
    lesson = await lesson_service.get_for(db, person, lesson_id)
    if body.answer == "just-once":
        await lesson_service.just_once(db, lesson, person, now=utcnow())
    else:
        await lesson_service.remember(
            db, lesson, person, now=utcnow(), text=body.text, for_everyone=body.for_everyone, drop=body.drop
        )
    return await _changed(db, runs, lesson, person)


async def reword(
    db: AsyncSession, access: Access, runs: RunManager, lesson_id: uuid.UUID, body: LessonPatchIn
) -> LessonOut:
    person = _person(access)
    lesson = await lesson_service.get_for(db, person, lesson_id)
    await lesson_service.reword(db, lesson, person, text=body.text, now=utcnow())
    return await _changed(db, runs, lesson, person)


async def remove(db: AsyncSession, access: Access, runs: RunManager, lesson_id: uuid.UUID) -> LessonOut:
    person = _person(access)
    lesson = await lesson_service.get_for(db, person, lesson_id)
    await lesson_service.remove(db, lesson, person, now=utcnow())
    return await _changed(db, runs, lesson, person)


def _person(access: Access) -> Person:
    return Person(access.user.id, access.org.id, teaches_everyone=bot_service.may_instruct(access.role))


async def _changed(db: AsyncSession, runs: RunManager, lesson: Lesson, person: Person) -> LessonOut:
    await db.commit()
    if lesson.thread_id is not None:
        runs.bus.announce(lesson.thread_id)
    (out,) = await _outs(db, [lesson], person)
    return out


async def _outs(db: AsyncSession, found: Sequence[Lesson], person: Person) -> list[LessonOut]:
    replaced = await lesson_service.by_ids(db, [lesson.replaces_id for lesson in found])
    return [_out(lesson, replaced.get(lesson.replaces_id) if lesson.replaces_id else None, person) for lesson in found]


def _out(lesson: Lesson, replaced: Lesson | None, person: Person) -> LessonOut:
    theirs = lesson.taught_by == person.id
    # In a group everyone saw the question; what someone made of it for their own chats is theirs.
    hidden = lesson.for_user_id not in (None, person.id)
    return LessonOut.model_validate(
        {
            "id": lesson.id,
            "bot_id": lesson.bot_id,
            "status": lesson.status,
            "text": "" if hidden else lesson.text,
            "signal": lesson.signal,
            "about": lesson.about,
            "for_everyone": lesson.for_user_id is None,
            "taught_by": lesson.taught_by,
            "thread_id": lesson.thread_id if theirs else None,
            "created_at": lesson.created_at,
            "answered_at": lesson.answered_at,
            "changed_by": lesson.changed_by,
            "changed_at": lesson.changed_at,
            "didnt_stick": lesson.slipped_at is not None,
            "replaces": _replaced_out(replaced, person),
            "can_answer": theirs and lesson.status in ("suggested", "declined"),
            "can_change": not hidden and (lesson.for_user_id is not None or person.teaches_everyone),
            "can_teach_everyone": person.teaches_everyone,
        }
    )


def _replaced_out(replaced: Lesson | None, person: Person) -> ReplacedLessonOut | None:
    if replaced is None or replaced.for_user_id not in (None, person.id):
        return None
    return ReplacedLessonOut(id=replaced.id, text=replaced.text, for_everyone=replaced.for_user_id is None)
