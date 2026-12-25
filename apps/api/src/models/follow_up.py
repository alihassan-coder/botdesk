import uuid
from datetime import datetime
from typing import Literal

from sqlalchemy import ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database import Base, CreatedAtMixin, IdMixin

# waiting: BotDesk starts the bot at `due_at`. came_back: it did, in `run_id`. cancelled: a person, the bot or
# BotDesk took it away (`reason`). missed: it was due, but couldn't run (`reason`); its person may run it still.
FollowUpStatus = Literal["waiting", "came_back", "cancelled", "missed"]


class FollowUp(IdMixin, CreatedAtMixin, Base):
    """One time at which a bot comes back to a chat by itself (ADR 0054), set by the bot in a run.

    When it's due, the `fire_follow_ups` job starts a run of the bot in the same chat, for the same person. A run
    that sets the next one makes a chain (`chain_id`), which ends: at `until`, or after a fixed number of times. A
    check that found nothing new moves its own follow-up on instead, so the chat stays quiet (`quiet_times`)."""

    __tablename__ = "follow_ups"
    __table_args__ = (
        Index("ix_follow_ups_status_due_at", "status", "due_at"),  # "which are due?" every minute
        Index("ix_follow_ups_thread_id_status", "thread_id", "status"),
        Index("ix_follow_ups_bot_id_status", "bot_id", "status"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    thread_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("threads.id", ondelete="CASCADE"))
    bot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("bots.id", ondelete="CASCADE"))
    # Whom the run that set it worked for; the run it starts works for them too.
    requester_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(120))  # one line for people
    instructions: Mapped[str] = mapped_column(Text)  # the bot's note to itself
    due_at: Mapped[datetime]
    timezone: Mapped[str] = mapped_column(String(64))  # its person's (IANA), for "in 3 days" and what the bot is told
    status: Mapped[str] = mapped_column(String(20), default="waiting")
    reason: Mapped[str | None] = mapped_column(Text)
    chain_id: Mapped[uuid.UUID] = mapped_column(index=True)  # the first follow-up's id
    until: Mapped[datetime | None]  # when the chain ends, as first set; a later one can only end it sooner
    most_times: Mapped[int]  # how often its chain may come back in all, fixed when the chain began
    times: Mapped[int] = mapped_column(default=0)  # how often it came back
    quiet_times: Mapped[int] = mapped_column(default=0)  # of those, with nothing new to say
    came_back_at: Mapped[datetime | None]  # the last time
    # What the run that set it was: words from an email don't turn into a clean order by waiting three days.
    tainted: Mapped[bool] = mapped_column(default=False)
    has_read: Mapped[bool] = mapped_column(default=False)
    security_level: Mapped[str] = mapped_column(String(30))  # that run's effective level: its cap
    set_key: Mapped[str] = mapped_column(String(200), unique=True)  # the call that set it, so a retry finds it
    set_by_run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"), index=True)
    # The run its chain began in, for what the person asked then.
    asked_in_run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"), index=True)
    run_id: Mapped[uuid.UUID | None] = mapped_column(  # the last it started
        ForeignKey("runs.id", ondelete="SET NULL"), index=True
    )
