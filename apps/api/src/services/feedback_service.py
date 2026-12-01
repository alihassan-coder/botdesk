"""Feedback on bots' replies: a person in the chat rates a reply thumbs up or down, with an optional note
(one per person per reply; rating again replaces it). A bot's summary counts the last 30 days; its notes
go to owners and admins only, since a note may quote a private chat. Callers own the transaction."""

import uuid
from datetime import timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import utcnow
from src.core.errors import BadRequest, Conflict, NotFound
from src.models import Bot, Message, MessageFeedback, User
from src.schemas.feedback import BotFeedbackOut, FeedbackNoteOut, FeedbackOut, Rating
from src.services import thread_service

WINDOW = timedelta(days=30)
NOTES_SHOWN = 20
NOT_A_REPLY = "Only a bot's reply can be rated."
NOT_HERE = "That message isn't in this chat."
BOT_REMOVED = "The bot that wrote this reply was removed, so it can't be rated."


async def _reply(
    db: AsyncSession, *, org_id: uuid.UUID, user_id: uuid.UUID, thread_id: uuid.UUID, message_id: uuid.UUID
) -> Message:
    """A bot's reply in a chat this person is in (404 otherwise, like the chat itself)."""
    thread = await thread_service.get_thread(db, org_id=org_id, user_id=user_id, thread_id=thread_id)
    message = await db.get(Message, message_id)
    if message is None or message.thread_id != thread.id:
        raise NotFound(NOT_HERE)
    if message.author_type != "bot" or message.author_id is None:
        raise BadRequest(NOT_A_REPLY)
    bot = await db.get(Bot, message.author_id)
    if bot is None or bot.org_id != org_id:  # removed since: its replies in groups stay, its feedback can't
        raise BadRequest(BOT_REMOVED)
    return message


def feedback_out(row: MessageFeedback) -> FeedbackOut:
    return FeedbackOut(message_id=row.message_id, rating=row.rating, note=row.note, updated_at=row.updated_at)


async def give(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    user_id: uuid.UUID,
    thread_id: uuid.UUID,
    message_id: uuid.UUID,
    rating: Rating,
    note: str | None,
) -> MessageFeedback:
    """Rate a reply (or change your rating)."""
    message = await _reply(db, org_id=org_id, user_id=user_id, thread_id=thread_id, message_id=message_id)
    note = (note or "").strip() or None
    row = await db.scalar(
        select(MessageFeedback).where(MessageFeedback.message_id == message.id, MessageFeedback.user_id == user_id)
    )
    if row is None:
        assert message.author_id is not None  # a bot's reply (checked)
        row = MessageFeedback(
            org_id=org_id,
            thread_id=message.thread_id,
            message_id=message.id,
            bot_id=message.author_id,
            user_id=user_id,
            rating=rating,
            note=note,
        )
        db.add(row)
    else:
        row.rating, row.note = rating, note
    try:
        await db.flush()
    except IntegrityError:  # the same person rating it twice at the same moment
        raise Conflict("You rated this reply a moment ago. Try again.") from None
    return row


async def take_back(
    db: AsyncSession, *, org_id: uuid.UUID, user_id: uuid.UUID, thread_id: uuid.UUID, message_id: uuid.UUID
) -> None:
    message = await _reply(db, org_id=org_id, user_id=user_id, thread_id=thread_id, message_id=message_id)
    await db.execute(
        delete(MessageFeedback).where(MessageFeedback.message_id == message.id, MessageFeedback.user_id == user_id)
    )


async def mine_in_thread(
    db: AsyncSession, *, org_id: uuid.UUID, user_id: uuid.UUID, thread_id: uuid.UUID
) -> list[MessageFeedback]:
    """Your ratings in a chat you're in."""
    thread = await thread_service.get_thread(db, org_id=org_id, user_id=user_id, thread_id=thread_id)
    return list(
        await db.scalars(
            select(MessageFeedback).where(MessageFeedback.thread_id == thread.id, MessageFeedback.user_id == user_id)
        )
    )


async def bot_summary(db: AsyncSession, bot_id: uuid.UUID, *, with_notes: bool) -> BotFeedbackOut:
    """How a bot's replies were rated in the last 30 days; the latest notes when `with_notes`."""
    since = utcnow() - WINDOW
    counts = dict(
        (
            await db.execute(
                select(MessageFeedback.rating, func.count())
                .where(MessageFeedback.bot_id == bot_id, MessageFeedback.updated_at >= since)
                .group_by(MessageFeedback.rating)
            )
        ).all()
    )
    notes: list[FeedbackNoteOut] = []
    if with_notes:
        rows = await db.execute(
            select(MessageFeedback, User.name)
            .join(User, User.id == MessageFeedback.user_id)
            .where(
                MessageFeedback.bot_id == bot_id,
                MessageFeedback.updated_at >= since,
                MessageFeedback.note.is_not(None),
            )
            .order_by(MessageFeedback.updated_at.desc())
            .limit(NOTES_SHOWN)
        )
        notes = [
            FeedbackNoteOut(
                rating=row.rating,
                note=row.note or "",
                by=name,
                message_id=row.message_id,
                thread_id=row.thread_id,
                updated_at=row.updated_at,
            )
            for row, name in rows
        ]
    return BotFeedbackOut(up=int(counts.get("up", 0)), down=int(counts.get("down", 0)), notes=notes)
