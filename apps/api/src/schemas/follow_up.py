import uuid
from datetime import datetime

from src.models.follow_up import FollowUpStatus
from src.schemas.common import ApiModel


class FollowUpOut(ApiModel):
    """One time at which a bot comes back to a chat by itself (ADR 0054). Everyone in the chat sees it."""

    id: uuid.UUID
    bot_id: uuid.UUID
    thread_id: uuid.UUID
    requester_id: uuid.UUID  # whom it's for: only they may run it now
    title: str
    instructions: str  # the bot's note to itself: what it will do
    due_at: datetime
    status: FollowUpStatus
    reason: str | None  # why it was missed, or cancelled when nobody pressed Cancel
    until: datetime | None  # when it stops coming back for this
    quiet_times: int  # how often it checked and found nothing new, without a message
    came_back_at: datetime | None
    created_at: datetime


class FollowUpRunOut(ApiModel):
    run_id: uuid.UUID
    thread_id: uuid.UUID
