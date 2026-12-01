"""Handles feedback on bots' replies. The rules are in feedback_service."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import Access
from src.schemas.feedback import BotFeedbackOut, FeedbackIn, FeedbackOut
from src.services import bot_service, feedback_service


async def give(
    db: AsyncSession, access: Access, thread_id: uuid.UUID, message_id: uuid.UUID, body: FeedbackIn
) -> FeedbackOut:
    row = await feedback_service.give(
        db,
        org_id=access.org.id,
        user_id=access.user.id,
        thread_id=thread_id,
        message_id=message_id,
        rating=body.rating,
        note=body.note,
    )
    await db.commit()
    await db.refresh(row)
    return feedback_service.feedback_out(row)


async def take_back(db: AsyncSession, access: Access, thread_id: uuid.UUID, message_id: uuid.UUID) -> None:
    await feedback_service.take_back(
        db, org_id=access.org.id, user_id=access.user.id, thread_id=thread_id, message_id=message_id
    )
    await db.commit()


async def mine(db: AsyncSession, access: Access, thread_id: uuid.UUID) -> list[FeedbackOut]:
    rows = await feedback_service.mine_in_thread(db, org_id=access.org.id, user_id=access.user.id, thread_id=thread_id)
    return [feedback_service.feedback_out(row) for row in rows]


async def of_bot(db: AsyncSession, access: Access, bot_id: uuid.UUID) -> BotFeedbackOut:
    bot = await bot_service.get_bot(db, access.org.id, bot_id)  # 404 for another organization's bot
    return await feedback_service.bot_summary(db, bot.id, with_notes=access.role in ("owner", "admin"))
