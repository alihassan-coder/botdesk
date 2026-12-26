import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status

from src.api.deps import Db, OrgAccess, Outbound
from src.api.keeps_nothing import keeps_nothing
from src.controllers import skill_controller
from src.schemas.skill import (
    BotSkillsIn,
    FoundSkillOut,
    SkillDetailOut,
    SkillImportIn,
    SkillIn,
    SkillOut,
    SkillPreviewIn,
    SkillPreviewOut,
    SkillUpdate,
)

router = APIRouter(prefix="/orgs/{org_id}", tags=["skills"])


@router.get("/skills")
async def list_skills(access: OrgAccess, db: Db) -> list[SkillOut]:
    """The organization's Skills library, by name, with the bots each is switched on for."""
    return await skill_controller.list_skills(db, access)


@router.post("/skills", status_code=status.HTTP_201_CREATED)
async def create_skill(body: SkillIn, access: OrgAccess, db: Db) -> SkillDetailOut:
    """Write a new skill: its name, when to use it, and what to do (owners and admins)."""
    return await skill_controller.create_skill(db, access, body)


@router.get("/skills/search")
async def search_skills_sh(
    access: OrgAccess, outbound: Outbound, q: Annotated[str, Query(max_length=100)] = ""
) -> list[FoundSkillOut]:
    """Search skills.sh (owners and admins)."""
    return await skill_controller.search_skills_sh(access, q, outbound)


@router.post("/skills/preview")
@keeps_nothing
async def preview_skills_sh(body: SkillPreviewIn, access: OrgAccess, db: Db, outbound: Outbound) -> SkillPreviewOut:
    """Every file of a skills.sh skill, before it's imported (owners and admins)."""
    return await skill_controller.preview_skills_sh(db, access, body.ref, outbound)


@router.post("/skills/import", status_code=status.HTTP_201_CREATED)
async def import_skills_sh(body: SkillImportIn, access: OrgAccess, db: Db, outbound: Outbound) -> SkillDetailOut:
    """Import a skills.sh skill as it was previewed: refused if it changed since (owners and admins)."""
    return await skill_controller.import_skills_sh(db, access, body, outbound)


@router.get("/skills/{skill_id}")
async def get_skill(skill_id: uuid.UUID, access: OrgAccess, db: Db) -> SkillDetailOut:
    """A skill with its instructions."""
    return await skill_controller.get_skill(db, access, skill_id)


@router.patch("/skills/{skill_id}")
async def update_skill(skill_id: uuid.UUID, body: SkillUpdate, access: OrgAccess, db: Db) -> SkillDetailOut:
    """Change what it says (owners and admins), or which bots have it (anyone who may edit bots)."""
    return await skill_controller.update_skill(db, access, skill_id, body)


@router.delete("/skills/{skill_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_skill(skill_id: uuid.UUID, access: OrgAccess, db: Db) -> None:
    """Remove it from the library, and from every bot that had it (owners and admins)."""
    await skill_controller.remove_skill(db, access, skill_id)


@router.get("/bots/{bot_id}/skills")
async def bot_skills(bot_id: uuid.UUID, access: OrgAccess, db: Db) -> list[uuid.UUID]:
    """The library's skills switched on for this bot."""
    return await skill_controller.bot_skills(db, access, bot_id)


@router.put("/bots/{bot_id}/skills")
async def set_bot_skills(bot_id: uuid.UUID, body: BotSkillsIn, access: OrgAccess, db: Db) -> list[uuid.UUID]:
    """Switch exactly these skills on for this bot."""
    return await skill_controller.set_bot_skills(db, access, bot_id, body)
