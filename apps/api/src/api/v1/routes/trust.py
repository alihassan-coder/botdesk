import uuid

from fastapi import APIRouter

from src.api.deps import Db, OrgAccess, Runs
from src.controllers import trust_controller
from src.schemas.trust import TrustAnswerIn, TrustOut

router = APIRouter(prefix="/orgs/{org_id}/bots/{bot_id}/trust", tags=["approvals"])


@router.get("")
async def get_trust(bot_id: uuid.UUID, access: OrgAccess, db: Db, runs: Runs) -> TrustOut:
    """The bot's record (ADR 0041 §3): what it does by itself, what it's earning, what it always asks for,
    the question it asks you and the latest decisions in your chats. Any member."""
    return await trust_controller.get_trust(db, access, runs, bot_id)


@router.post("/{promotion_id}")
async def answer(
    bot_id: uuid.UUID, promotion_id: uuid.UUID, body: TrustAnswerIn, access: OrgAccess, db: Db, runs: Runs
) -> TrustOut:
    """Answer what the bot asks: `yes` (saves an approval rule), `not-yet` or `never`. `yes` also gives back
    what it lost, and `not-yet` lets go of a "never". Only people who may decide the approval it came from
    (403). Once: 409 when someone answered first, or one of these was denied or changed meanwhile."""
    return await trust_controller.answer(db, access, runs, bot_id, promotion_id, body)
