"""Handles the Skills library (ADR 0025): list and read for everyone in the organization; write,
change, remove and import from skills.sh for owners and admins; a bot's Skills tab for anyone who
may edit the bot. The rules are in skill_service."""

import uuid

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import Access
from src.schemas.skill import (
    BotSkillsIn,
    FoundSkillOut,
    SkillDetailOut,
    SkillImportIn,
    SkillIn,
    SkillOut,
    SkillPreviewOut,
    SkillUpdate,
)
from src.services import bot_service, skill_service


async def list_skills(db: AsyncSession, access: Access) -> list[SkillOut]:
    skills = await skill_service.library(db, access.org.id)
    bots = await skill_service.bots_of(db, [skill.id for skill in skills])
    return [skill_service.skill_out(skill, bots[skill.id]) for skill in skills]


async def get_skill(db: AsyncSession, access: Access, skill_id: uuid.UUID) -> SkillDetailOut:
    skill = await skill_service.get(db, access.org.id, skill_id)
    return skill_service.skill_detail_out(skill, (await skill_service.bots_of(db, [skill.id]))[skill.id])


async def create_skill(db: AsyncSession, access: Access, body: SkillIn) -> SkillDetailOut:
    access.require_admin()
    skill = await skill_service.create(
        db,
        org_id=access.org.id,
        created_by=access.user.id,
        name=body.name,
        description=body.description,
        instructions=body.instructions,
    )
    await db.commit()
    return skill_service.skill_detail_out(skill, [])


async def update_skill(db: AsyncSession, access: Access, skill_id: uuid.UUID, body: SkillUpdate) -> SkillDetailOut:
    """Owners and admins change what it says; anyone who may edit bots changes which bots have it."""
    if body.description is not None or body.instructions is not None:
        access.require_admin()
    skill = await skill_service.get(db, access.org.id, skill_id)
    await skill_service.update(
        db, skill, description=body.description, instructions=body.instructions, bot_ids=body.bot_ids
    )
    await db.commit()
    await db.refresh(skill)
    return skill_service.skill_detail_out(skill, (await skill_service.bots_of(db, [skill.id]))[skill.id])


async def remove_skill(db: AsyncSession, access: Access, skill_id: uuid.UUID) -> None:
    access.require_admin()
    await skill_service.remove(db, await skill_service.get(db, access.org.id, skill_id))
    await db.commit()


# skills.sh: only owners and admins add to the library, so only they look.


async def search_skills_sh(
    access: Access, query: str, transport: httpx.AsyncBaseTransport | None
) -> list[FoundSkillOut]:
    access.require_admin()
    return await skill_service.search(query, transport)


async def preview_skills_sh(
    db: AsyncSession, access: Access, ref: str, transport: httpx.AsyncBaseTransport | None
) -> SkillPreviewOut:
    access.require_admin()
    return await skill_service.preview(db, access.org.id, ref, transport)


async def import_skills_sh(
    db: AsyncSession, access: Access, body: SkillImportIn, transport: httpx.AsyncBaseTransport | None
) -> SkillDetailOut:
    access.require_admin()
    skill = await skill_service.import_skill(
        db, org_id=access.org.id, created_by=access.user.id, ref=body.ref, expected_hash=body.hash, transport=transport
    )
    await db.commit()
    return skill_service.skill_detail_out(skill, [])


# A bot's Skills tab


async def bot_skills(db: AsyncSession, access: Access, bot_id: uuid.UUID) -> list[uuid.UUID]:
    bot = await bot_service.get_bot(db, access.org.id, bot_id)  # 404 for another org's bot
    return await skill_service.skill_ids_of_bot(db, bot.id)


async def set_bot_skills(db: AsyncSession, access: Access, bot_id: uuid.UUID, body: BotSkillsIn) -> list[uuid.UUID]:
    bot = await bot_service.get_bot(db, access.org.id, bot_id)
    await skill_service.set_bot_skills(db, bot, body.skill_ids)
    await db.commit()
    return await skill_service.skill_ids_of_bot(db, bot.id)
