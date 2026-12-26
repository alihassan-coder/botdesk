import uuid
from typing import Annotated

from fastapi import APIRouter, Query

from src.api.deps import Db, OrgAccess, Runs
from src.controllers import lesson_controller
from src.schemas.lesson import BotLessonsOut, LessonAnswerIn, LessonOut, LessonPatchIn

router = APIRouter(prefix="/orgs/{org_id}", tags=["lessons"])


@router.get("/lessons")
async def list_lessons(
    access: OrgAccess, db: Db, thread_id: Annotated[uuid.UUID, Query(alias="threadId")]
) -> list[LessonOut]:
    """What a chat's lesson cards show, the newest first (at most 200). 404 unless you're in the chat."""
    return await lesson_controller.in_chat(db, access, thread_id)


@router.get("/bots/{bot_id}/lessons")
async def bot_lessons(bot_id: uuid.UUID, access: OrgAccess, db: Db, runs: Runs) -> BotLessonsOut:
    """What a bot was taught for everyone, and by you for your own chats with it. Any member; another member's
    own lessons are never listed."""
    return await lesson_controller.of_bot(db, access, runs, bot_id)


@router.post("/lessons/{lesson_id}/answer")
async def answer(lesson_id: uuid.UUID, body: LessonAnswerIn, access: OrgAccess, db: Db, runs: Runs) -> LessonOut:
    """Only the person who corrected the bot (403). 409 when it was answered already, and with a code when there's
    something to do about it: `lessons_full` (no room: send it again with the lessons to `drop`), and
    `lessons_changed` (what it `replaces` isn't what the person read any more: show it again)."""
    return await lesson_controller.answer(db, access, runs, lesson_id, body)


@router.patch("/lessons/{lesson_id}")
async def reword(lesson_id: uuid.UUID, body: LessonPatchIn, access: OrgAccess, db: Db, runs: Runs) -> LessonOut:
    """Other words for a kept lesson. One for everyone: whoever may change the bot's instructions."""
    return await lesson_controller.reword(db, access, runs, lesson_id, body)


@router.delete("/lessons/{lesson_id}")
async def remove(lesson_id: uuid.UUID, access: OrgAccess, db: Db, runs: Runs) -> LessonOut:
    """The bot stops working this way. Answer it with `remember` to put it back, which takes the place of the one
    that stands there by then."""
    return await lesson_controller.remove(db, access, runs, lesson_id)
