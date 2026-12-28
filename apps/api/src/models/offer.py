import uuid
from datetime import datetime
from typing import Literal

from sqlalchemy import JSON, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database import Base, CreatedAtMixin, IdMixin

OfferStatus = Literal["open", "accepted", "declined"]


class Offer(IdMixin, CreatedAtMixin, Base):
    """A bot's question, on a card, whether it should do by itself what a person keeps asking it for at the same time
    (ADR 0065). A yes makes an ordinary routine. No request is offered twice, so a row stays after its answer; it goes
    with its person, its bot and the organization."""

    __tablename__ = "offers"
    __table_args__ = (Index("ix_offers_user_id_bot_id", "user_id", "bot_id"),)

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))  # who asked, and answers
    bot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("bots.id", ondelete="CASCADE"), index=True)
    thread_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("threads.id", ondelete="SET NULL"), index=True)
    words: Mapped[str] = mapped_column(Text)  # their last message, letter for letter: what the routine works from
    name: Mapped[str] = mapped_column(String(120))  # what the routine is called, unless they change it
    # When they asked, the oldest first (ISO, UTC): what the card says.
    asked_at: Mapped[list[str]] = mapped_column(JSON().with_variant(JSONB(), "postgresql"))
    cron: Mapped[str] = mapped_column(String(120))
    timezone: Mapped[str] = mapped_column(String(64))  # theirs (IANA), when it was offered
    status: Mapped[str] = mapped_column(String(10), default="open")
    answered_at: Mapped[datetime | None]
    # What a yes made. Empty again once that routine is removed.
    routine_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("routines.id", ondelete="SET NULL"), index=True)
