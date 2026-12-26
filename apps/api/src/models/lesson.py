import uuid
from datetime import datetime
from typing import Literal

from sqlalchemy import ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database import Base, CreatedAtMixin, IdMixin

LESSON_CHARS = 300

# What a person did that showed how they want it: told the bot outright, refused with a note, changed what it was
# about to do, or undid what it did.
LessonSignal = Literal["told", "denied", "edited", "undone"]
# writing: BotDesk still has to look at what the person did. nothing: it looked, and there's nothing to suggest.
# suggested: the card asks. kept: the bot works this way. declined: "just this once". replaced, removed: it was kept.
LessonStatus = Literal["writing", "nothing", "suggested", "kept", "declined", "replaced", "removed"]


class Lesson(IdMixin, CreatedAtMixin, Base):
    """One sentence a bot works by, because a person corrected it and said yes to exactly these words (ADR 0062).

    It starts as BotDesk's one look at a run in which somebody corrected the bot (`run_id` is unique: one look,
    so one suggestion at most). Only `kept` ones reach the bot."""

    __tablename__ = "lessons"
    __table_args__ = (Index("ix_lessons_bot_id_status", "bot_id", "status"),)

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    bot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("bots.id", ondelete="CASCADE"))
    # Where the person corrected it. Empty once that chat is deleted: a lesson outlives it.
    run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"), unique=True)
    thread_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("threads.id", ondelete="SET NULL"), index=True)
    signal: Mapped[str] = mapped_column(String(10))
    about: Mapped[str] = mapped_column(String(160), default="")  # what kind of action: "Send an email"
    said: Mapped[str | None] = mapped_column(Text)  # `told`: the person's own words, as they wrote them
    text: Mapped[str] = mapped_column(String(LESSON_CHARS), default="")
    status: Mapped[str] = mapped_column(String(10), default="writing")
    # Whose chats with the bot it's for. Empty: everyone's.
    for_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # Who corrected the bot. Only they answer the card.
    taught_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    # The kept lesson this one says the opposite of: a yes puts it in that one's place.
    replaces_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("lessons.id", ondelete="SET NULL"), index=True)
    answered_at: Mapped[datetime | None]  # the last yes, no or removal
    changed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    changed_at: Mapped[datetime | None]  # its words were changed after it was kept
    slipped_at: Mapped[datetime | None]  # the bot was corrected for this again: it didn't stick
