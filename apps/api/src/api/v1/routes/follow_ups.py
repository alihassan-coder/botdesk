import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status

from src.api.deps import Db, OrgAccess, Runs
from src.controllers import follow_up_controller
from src.schemas.follow_up import FollowUpOut, FollowUpRunOut

router = APIRouter(prefix="/orgs/{org_id}/follow-ups", tags=["follow-ups"])


@router.get("")
async def list_follow_ups(
    access: OrgAccess,
    db: Db,
    thread_id: Annotated[uuid.UUID | None, Query(alias="threadId")] = None,
    bot_id: Annotated[uuid.UUID | None, Query(alias="botId")] = None,
    waiting: bool = False,
) -> list[FollowUpOut]:
    """When bots come back by themselves, in the chats you're in. `?waiting=true`: only those still to come, the
    next one first; else the newest first (at most 200)."""
    return await follow_up_controller.list_follow_ups(db, access, thread_id=thread_id, bot_id=bot_id, waiting=waiting)


@router.post("/{follow_up_id}/cancel")
async def cancel(follow_up_id: uuid.UUID, access: OrgAccess, db: Db, runs: Runs) -> FollowUpOut:
    """Anyone in its chat. 409 when it isn't waiting any more."""
    return await follow_up_controller.cancel(db, access, runs, follow_up_id)


@router.post("/{follow_up_id}/run-now", status_code=status.HTTP_202_ACCEPTED)
async def run_now(follow_up_id: uuid.UUID, access: OrgAccess, db: Db, runs: Runs) -> FollowUpRunOut:
    """Don't wait for its time, or run one that was missed. Only the person it's for."""
    return await follow_up_controller.run_now(db, access, runs, follow_up_id)
