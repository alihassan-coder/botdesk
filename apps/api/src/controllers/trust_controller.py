"""Handles a bot's record as an employee (ADR 0041 §3): showing it, and answering what the bot asks."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import Access
from src.core.errors import Conflict
from src.runtime.runner import RunManager
from src.schemas.trust import TrustAnswerIn, TrustOut
from src.services import bot_service, mcp_server_service, trust_record_service, trust_service


async def get_trust(db: AsyncSession, access: Access, runs: RunManager, bot_id: uuid.UUID) -> TrustOut:
    bot = await bot_service.get_bot(db, access.org.id, bot_id)
    return await trust_record_service.record(
        db,
        org=access.org,
        bot=bot,
        user_id=access.user.id,
        admin=access.role in ("owner", "admin"),
        # The organization's MCP servers too, so their tools get their titles.
        registry=await mcp_server_service.org_registry(db, runs.registry, access.org.id, runs.mcp),
        goal=trust_service.goal(runs.settings),
    )


async def answer(
    db: AsyncSession,
    access: Access,
    runs: RunManager,
    bot_id: uuid.UUID,
    promotion_id: uuid.UUID,
    body: TrustAnswerIn,
) -> TrustOut:
    await bot_service.get_bot(db, access.org.id, bot_id)
    answered = await trust_service.answer(
        db,
        org_id=access.org.id,
        bot_id=bot_id,
        user_id=access.user.id,
        promotion_id=promotion_id,
        answer=body.answer,
        registry=await mcp_server_service.org_registry(db, runs.registry, access.org.id, runs.mcp),
    )
    await db.commit()
    if answered.promotion.thread_id is not None:
        runs.bus.announce(answered.promotion.thread_id)
    if answered.corrected:
        raise Conflict(trust_service.CORRECTED)
    return await get_trust(db, access, runs, bot_id)
