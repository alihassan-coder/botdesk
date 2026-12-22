"""Handles a bot's approval rules, "Always allow" (ADR 0026): list them, remove one. Rules are
saved while approving (`approval_controller.decide`) and by a promotion (`trust_controller.answer`)."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import Access
from src.runtime.runner import RunManager
from src.schemas.approval import ApprovalRuleOut
from src.services import approval_rule_service, bot_service, mcp_server_service, trust_service


async def list_rules(db: AsyncSession, access: Access, runs: RunManager, bot_id: uuid.UUID) -> list[ApprovalRuleOut]:
    await bot_service.get_bot(db, access.org.id, bot_id)
    views = await approval_rule_service.list_rules(db, org_id=access.org.id, bot_id=bot_id)
    # The organization's MCP servers too, so their tools get their titles.
    registry = await mcp_server_service.org_registry(db, runs.registry, access.org.id, runs.mcp)
    return [approval_rule_service.rule_out(view, registry) for view in views]


async def remove_rule(db: AsyncSession, access: Access, bot_id: uuid.UUID, rule_id: uuid.UUID) -> None:
    await bot_service.get_bot(db, access.org.id, bot_id)
    rule = await approval_rule_service.remove(
        db,
        org_id=access.org.id,
        bot_id=bot_id,
        rule_id=rule_id,
        user_id=access.user.id,
        admin=access.role in ("owner", "admin"),
    )
    await trust_service.rule_removed(db, rule, user_id=access.user.id)
    await db.commit()
