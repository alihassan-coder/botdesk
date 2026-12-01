import uuid
from datetime import datetime
from typing import Literal

from pydantic import Field

from src.schemas.common import ApiModel

Rating = Literal["up", "down"]


class FeedbackIn(ApiModel):
    rating: Rating
    note: str | None = Field(default=None, max_length=1000)  # what was good or wrong


class FeedbackOut(ApiModel):
    """Your feedback on one reply."""

    message_id: uuid.UUID
    rating: Rating
    note: str | None
    updated_at: datetime


class FeedbackNoteOut(ApiModel):
    """One note in a bot's summary (owners and admins see them: a note may quote a private chat)."""

    rating: Rating
    note: str
    by: str  # who wrote it
    message_id: uuid.UUID
    thread_id: uuid.UUID
    updated_at: datetime  # when it was given, or last changed


class BotFeedbackOut(ApiModel):
    """How a bot's replies were rated in the last 30 days."""

    up: int
    down: int
    notes: list[FeedbackNoteOut]  # the latest with a note; empty for members
