import uuid
from datetime import datetime

from sqlalchemy import ForeignKey, String, Text, false, true
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database import Base, CreatedAtMixin, IdMixin, utcnow


class TracingSetting(IdMixin, CreatedAtMixin, Base):
    """The organization's LangSmith tracing (ADR 0023): its own key, sealed by the vault (people see
    `key_hint`, its last 4 characters), where to send traces and whether to now. One per organization."""

    __tablename__ = "tracing_settings"

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), unique=True)
    provider: Mapped[str] = mapped_column(String(20), default="langsmith")
    encrypted_key: Mapped[str] = mapped_column(Text)
    key_hint: Mapped[str] = mapped_column(String(8))
    region: Mapped[str] = mapped_column(String(8), default="us")  # "us" | "eu"
    project: Mapped[str] = mapped_column(String(100), default="botdesk")
    workspace_id: Mapped[str | None] = mapped_column(String(64))
    # Off: the key is kept, nothing is sent. Hidden contents: names, timings, tokens and errors only.
    enabled: Mapped[bool] = mapped_column(default=True, server_default=true())
    hide_contents: Mapped[bool] = mapped_column(default=False, server_default=false())
    checked_at: Mapped[datetime | None] = mapped_column()
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
