import uuid
from datetime import datetime
from typing import Any, Literal

from sqlalchemy import ForeignKey, Index, String, Text, func, sql
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database import Base, CreatedAtMixin, IdMixin, utcnow

ThreadKind = Literal["dm", "group"]
ParticipantType = Literal["user", "bot"]
AuthorType = Literal["user", "bot", "system"]
MessageStatus = Literal["streaming", "complete", "error"]


class Thread(IdMixin, CreatedAtMixin, Base):
    """A conversation. A DM is you and one bot (private to you); a group has people and bots."""

    __tablename__ = "threads"

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(10))
    title: Mapped[str] = mapped_column(String(120))
    # DMs: the bot this chat is with. Removing the bot removes its DMs.
    bot_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("bots.id", ondelete="CASCADE"), index=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    # Groups: the bot that answers a member's message that mentions no bot (ADR 0009). Optional.
    lead_bot_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("bots.id", ondelete="SET NULL"))
    # The messaging app it was started from ("slack", ADR 0063). Such a DM is one of many with its bot, and has a
    # title of its own; the DM people open from the bot itself has none.
    began_in: Mapped[str | None] = mapped_column(String(20), default=None)
    last_message_at: Mapped[datetime] = mapped_column(default=utcnow)
    # A running summary of the messages older than what a run reads (ADR 0019): it covers every
    # message up to the one at `summary_through` with id `summary_through_id` (ties on the time go
    # by id), and is tainted when any of them was written by a tainted run. Kept when old messages
    # are deleted: it's what remains of them (so the id is no foreign key).
    summary: Mapped[str | None] = mapped_column(Text, default=None)
    summary_through: Mapped[datetime | None] = mapped_column(default=None)
    summary_through_id: Mapped[uuid.UUID | None] = mapped_column(default=None)
    summary_tainted: Mapped[bool] = mapped_column(default=False, server_default=sql.false())


class ThreadParticipant(Base):
    """Who is in a thread: people and bots. Only people in a thread can see it."""

    __tablename__ = "thread_participants"

    thread_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("threads.id", ondelete="CASCADE"), primary_key=True)
    participant_type: Mapped[str] = mapped_column(String(10), primary_key=True)
    participant_id: Mapped[uuid.UUID] = mapped_column(primary_key=True, index=True)
    # People: when they last read the chat. Messages after it, by someone else, are unread. Starts
    # when they join, so joining a group doesn't make its history unread. Unused for bots.
    last_read_at: Mapped[datetime] = mapped_column(default=utcnow, server_default=func.now())


class Message(IdMixin, CreatedAtMixin, Base):
    """One message. Its content is a list of parts (text now; cards like approvals later)."""

    __tablename__ = "messages"
    __table_args__ = (Index("ix_messages_thread_id_created_at", "thread_id", "created_at"),)

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    thread_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("threads.id", ondelete="CASCADE"))
    author_type: Mapped[str] = mapped_column(String(10))
    author_id: Mapped[uuid.UUID | None]
    parts: Mapped[list[dict[str, Any]]]
    status: Mapped[str] = mapped_column(String(12), default="complete")
    # A bot's reply: a short digest of what its tools did and found (`runtime/work_digest.py`), which its
    # later runs read with it. Loaded only for them: people see the reply's cards instead.
    work: Mapped[dict[str, Any] | None] = mapped_column(deferred=True)

    @property
    def text(self) -> str:
        """The message's text parts, joined."""
        return "\n".join(str(part.get("text", "")) for part in self.parts if part.get("type") == "text")
