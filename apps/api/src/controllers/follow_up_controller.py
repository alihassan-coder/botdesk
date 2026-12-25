"""Handles follow-up requests (ADR 0054). Everyone in a chat sees the follow-ups set there and may cancel one, as they
may stop a run; only the person one is for runs it now, since it acts for them. Bots set them, people don't."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import Access
from src.core.database import utcnow
from src.runtime.runner import RunManager
from src.schemas.follow_up import FollowUpOut, FollowUpRunOut
from src.services import follow_up_service


async def list_follow_ups(
    db: AsyncSession, access: Access, *, thread_id: uuid.UUID | None, bot_id: uuid.UUID | None, waiting: bool
) -> list[FollowUpOut]:
    found = await follow_up_service.list_for(
        db, org_id=access.org.id, user_id=access.user.id, thread_id=thread_id, bot_id=bot_id, waiting=waiting
    )
    return [FollowUpOut.model_validate(follow_up) for follow_up in found]


async def cancel(db: AsyncSession, access: Access, runs: RunManager, follow_up_id: uuid.UUID) -> FollowUpOut:
    follow_up = await follow_up_service.get_for(
        db, org_id=access.org.id, user_id=access.user.id, follow_up_id=follow_up_id
    )
    follow_up_service.cancel(db, follow_up)
    await db.commit()
    runs.bus.announce(follow_up.thread_id)
    return FollowUpOut.model_validate(follow_up)


async def run_now(db: AsyncSession, access: Access, runs: RunManager, follow_up_id: uuid.UUID) -> FollowUpRunOut:
    follow_up = await follow_up_service.get_for(
        db, org_id=access.org.id, user_id=access.user.id, follow_up_id=follow_up_id
    )
    run = await follow_up_service.run_now(db, follow_up, user_id=access.user.id, now=utcnow(), settings=runs.settings)
    await runs.start(db, [run])
    await db.commit()
    runs.bus.announce(run.thread_id)
    return FollowUpRunOut(run_id=run.id, thread_id=run.thread_id)
