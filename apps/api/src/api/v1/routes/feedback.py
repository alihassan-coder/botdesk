import uuid

from fastapi import APIRouter, status

from src.api.deps import Db, OrgAccess
from src.controllers import feedback_controller
from src.schemas.feedback import BotFeedbackOut, FeedbackIn, FeedbackOut

router = APIRouter(prefix="/orgs/{org_id}", tags=["feedback"])


@router.put("/threads/{thread_id}/messages/{message_id}/feedback")
async def give_feedback(
    thread_id: uuid.UUID, message_id: uuid.UUID, body: FeedbackIn, access: OrgAccess, db: Db
) -> FeedbackOut:
    """Rate a bot's reply thumbs up or down, with an optional note (rating again replaces it)."""
    return await feedback_controller.give(db, access, thread_id, message_id, body)


@router.delete("/threads/{thread_id}/messages/{message_id}/feedback", status_code=status.HTTP_204_NO_CONTENT)
async def take_back_feedback(thread_id: uuid.UUID, message_id: uuid.UUID, access: OrgAccess, db: Db) -> None:
    """Take your rating back."""
    await feedback_controller.take_back(db, access, thread_id, message_id)


@router.get("/threads/{thread_id}/feedback")
async def my_feedback(thread_id: uuid.UUID, access: OrgAccess, db: Db) -> list[FeedbackOut]:
    """Your ratings in this chat."""
    return await feedback_controller.mine(db, access, thread_id)


@router.get("/bots/{bot_id}/feedback")
async def bot_feedback(bot_id: uuid.UUID, access: OrgAccess, db: Db) -> BotFeedbackOut:
    """How the bot's replies were rated in the last 30 days. The notes are for owners and admins."""
    return await feedback_controller.of_bot(db, access, bot_id)
