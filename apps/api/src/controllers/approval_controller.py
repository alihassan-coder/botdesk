"""Handles approval requests: list them, look at one, decide one.

Deciding saves the decision, its event and the job that resumes the paused run in one
transaction, so a run never continues on a decision that wasn't saved, and a saved decision
always gets its run moving again. What it does to the bot's trust (ADR 0041 §3) is in there too.
"""

import uuid
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import Access
from src.core.errors import Conflict
from src.models import Run
from src.models.approval import ApprovalStatus
from src.plugins.registry import ToolRegistry
from src.runtime.runner import RunManager
from src.schemas.approval import ApprovalOut, DecisionIn
from src.services import (
    approval_service,
    local_turn_waits,
    org_plugins,
    run_event_service,
    trust_record_service,
    trust_service,
)
from src.services.approval_service import ApprovalView


async def _registry(db: AsyncSession, access: Access, runs: RunManager) -> ToolRegistry:
    """The loaded plugins plus this organization's MCP servers, so their cards get a schema and edits."""
    return await org_plugins.org_registry(db, runs.registry, access.org.id, runs.mcp)


async def list_approvals(
    db: AsyncSession,
    access: Access,
    runs: RunManager,
    *,
    status: ApprovalStatus | None,
    bot_id: uuid.UUID | None,
    thread_id: uuid.UUID | None,
    limit: int,
    before: datetime | None,
    before_id: uuid.UUID | None,
) -> list[ApprovalOut]:
    views = await approval_service.list_approvals(
        db,
        org_id=access.org.id,
        user_id=access.user.id,
        status=status,
        bot_id=bot_id,
        thread_id=thread_id,
        limit=limit,
        before=before,
        before_id=before_id,
    )
    return await _shown(db, access, runs, views, await _registry(db, access, runs))


async def _shown(
    db: AsyncSession, access: Access, runs: RunManager, views: list[ApprovalView], registry: ToolRegistry
) -> list[ApprovalOut]:
    """The cards as this person sees them, with the bot's record and what it asks them (ADR 0041)."""
    said = await trust_record_service.for_approvals(
        db, views, user_id=access.user.id, registry=registry, goal=trust_service.goal(runs.settings)
    )
    nothing = trust_record_service.ApprovalTrust()
    cards = []
    for view in views:
        trust = said.get(view.approval.id, nothing)
        cards.append(approval_service.approval_out(view, registry, record=trust.record, promotion=trust.promotion))
    return cards


async def get_approval(db: AsyncSession, access: Access, runs: RunManager, approval_id: uuid.UUID) -> ApprovalOut:
    view = await approval_service.get_approval(
        db, org_id=access.org.id, user_id=access.user.id, approval_id=approval_id
    )
    (shown,) = await _shown(db, access, runs, [view], await _registry(db, access, runs))
    return shown


async def picture(db: AsyncSession, access: Access, approval_id: uuid.UUID) -> bytes:
    return await approval_service.picture_of(db, org_id=access.org.id, user_id=access.user.id, approval_id=approval_id)


async def decide(
    db: AsyncSession, access: Access, runs: RunManager, approval_id: uuid.UUID, body: DecisionIn
) -> ApprovalOut:
    approve = body.decision == "approve"
    registry = await _registry(db, access, runs)
    decided = await approval_service.decide(
        db,
        org_id=access.org.id,
        user=access.user,
        approval_id=approval_id,
        approve=approve,
        edited_args=body.edited_args,
        registry=registry,
        remember=body.remember,
        note=body.note,
    )
    approval = decided.view.approval
    run_event_service.add_event(
        db,
        org_id=approval.org_id,
        thread_id=approval.thread_id,
        run_id=approval.run_id,
        kind="approval_decided",
        data={"approval": approval_service.approval_json(decided.view, registry)},
    )
    trust_changed = await trust_service.decided(
        db,
        approval,
        registry=registry,
        goal=trust_service.goal(runs.settings),
        user_id=access.user.id,
        remembered=body.remember is not None and not decided.expired,
    )
    if trust_changed:
        trust_service.add_trust_event(db, approval.org_id, approval.thread_id, approval.bot_id, approval_id=approval.id)
    run = await db.get(Run, approval.run_id)
    # It carries on with the decision (expired counts as no). One a local agent asked for isn't what its
    # run waits for: the desktop app reads the decision, and its agent carries on (ADR 0033, 0036). With no agent
    # there, because the turn waits (ADR 0040), a job sees to it.
    if approval.local_turn_id is not None:
        if await local_turn_waits.has_no_agent(db, approval.local_turn_id):
            await runs.settle_local_turn(db, approval.local_turn_id)
    elif run is not None:
        await runs.resume(db, run)
    await db.commit()
    runs.bus.announce(approval.thread_id)

    if decided.expired:
        raise Conflict(approval_service.EXPIRED)
    (shown,) = await _shown(db, access, runs, [decided.view], registry)
    return shown
