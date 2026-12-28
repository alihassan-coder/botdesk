import uuid
from datetime import datetime
from typing import Literal

from pydantic import Field

from src.models.bot import SecurityLevel
from src.models.offer import OfferStatus
from src.schemas.common import ApiModel
from src.schemas.routine import RoutineIn


class OfferBase(ApiModel):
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


class OfferTeammate(ApiModel):
    name: str
    without_asking: list[str]  # like the offer's own


class OfferOut(OfferBase):
    """With what stays true when the bot does it by itself, for you and as things are now."""

    security_level: SecurityLevel  # the strictest of the bot's and your organization's
    # What it does without asking although this level asks: saved with "Always allow", or trust it earned. Like
    # "Send an email (sales@acme.dev)". At `autonomous`, only what's on your computer.
    without_asking: list[str]
    # While it's open: the teammates that did a part of it when you asked, and do something without asking.
    teammates: list[OfferTeammate]
    other_teammates: bool  # another bot it could ask does something without asking too
    computer_agent: str | None  # `claude-code`, `codex`…: it can only start while your computer that has it is on


class OfferAnswerIn(ApiModel):
    """`yes` makes the routine, also after a `no`. The same answer twice changes nothing."""

    answer: Literal["yes", "no"]
    routine: RoutineIn | None = Field(default=None)  # as you changed it first; left out: as the card said
