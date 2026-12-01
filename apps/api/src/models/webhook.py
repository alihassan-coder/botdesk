import uuid
from datetime import datetime

from sqlalchemy import ForeignKey, Index, String, Text, true
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database import Base, CreatedAtMixin, IdMixin, utcnow


class Webhook(IdMixin, CreatedAtMixin, Base):
    """A bot's webhook (ADR 0027): a secret URL any app can post events to. Each event starts a task in
    the bot's DM with whoever added it, acting for them, tainted (the body came from outside). Only the
    secret's SHA-256 is kept; `secret_hint` is its last 4 characters, to tell webhooks apart."""

    __tablename__ = "webhooks"
    __table_args__ = (Index("ix_webhooks_bot_id", "bot_id"),)

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    bot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("bots.id", ondelete="CASCADE"))
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(80))
    instructions: Mapped[str] = mapped_column(Text)  # what to do with each event (an owner's or admin's words)
    secret_hash: Mapped[str] = mapped_column(String(64), unique=True)
    secret_hint: Mapped[str] = mapped_column(String(8))
    enabled: Mapped[bool] = mapped_column(default=True, server_default=true())
    received: Mapped[int] = mapped_column(default=0, server_default="0")
    last_received_at: Mapped[datetime | None]
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
