import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database import Base, CreatedAtMixin, IdMixin, utcnow


class Skill(IdMixin, CreatedAtMixin, Base):
    """A skill in the organization's library (ADR 0025): know-how in the Agent Skills folder format,
    its files kept as text (`SKILL.md` first, then reference files), one copy for every bot that is
    given it. `source` says where it came from: written here, or imported from skills.sh
    (`source_ref` is "owner/repo/skill" and `source_hash` the download's hash)."""

    __tablename__ = "skills"
    __table_args__ = (UniqueConstraint("org_id", "name", name="uq_skills_org_id_name"),)

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(64))  # lowercase letters, digits and hyphens
    description: Mapped[str] = mapped_column(Text)  # when to use it: what the bot reads to choose it
    files: Mapped[list[dict[str, Any]]] = mapped_column(default=list)  # [{"path", "contents"}]
    source: Mapped[str] = mapped_column(String(20), default="custom")  # "custom" | "skills.sh"
    source_ref: Mapped[str | None] = mapped_column(String(300))
    source_hash: Mapped[str | None] = mapped_column(String(128))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class BotSkill(IdMixin, CreatedAtMixin, Base):
    """A skill switched on for a bot (its Skills tab). The bot lists it, and reads it when a task needs it."""

    __tablename__ = "bot_skills"
    __table_args__ = (
        UniqueConstraint("bot_id", "skill_id", name="uq_bot_skills_bot_id_skill_id"),
        Index("ix_bot_skills_skill_id", "skill_id"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    bot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("bots.id", ondelete="CASCADE"))
    skill_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("skills.id", ondelete="CASCADE"))
