import uuid
from datetime import datetime
from typing import Literal

from pydantic import Field

from src.models.offer import OfferStatus
from src.schemas.common import ApiModel
from src.schemas.routine import RoutineIn


class OfferOut(ApiModel):
    """A bot's question whether to do by itself what you keep asking for (ADR 0065), and what became of it."""

    id: uuid.UUID
    bot_id: uuid.UUID
    status: OfferStatus
    name: str  # what the routine is called, unless you change it
    words: str  # your last message, letter for letter: what the routine works from
    asked_at: list[datetime]  # when you asked, the oldest first
    cron: str
    timezone: str
    routine_id: uuid.UUID | None  # what a yes made (null: not yet, or it was removed since)
    created_at: datetime
    answered_at: datetime | None


class OfferAnswerIn(ApiModel):
    """`yes` makes the routine, also after a `no`. The same answer twice changes nothing."""

    answer: Literal["yes", "no"]
    routine: RoutineIn | None = Field(default=None)  # as you changed it first; left out: as the card said
