from datetime import datetime

from sqlalchemy import SmallInteger, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database import Base


class WorkerState(Base):
    """The worker of a server that sleeps (ADR 0061, WORKER_SLEEPS). One row for the whole server: whoever wakes the
    worker, and the worker before it falls asleep, locks it first. Empty where the worker is always on."""

    __tablename__ = "worker_state"

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)
    state: Mapped[str] = mapped_column(String(10))  # "awake" | "asleep" | "waking"
    since: Mapped[datetime]
    # The worker may sleep once both ways of waking it have worked. An API asked Vercel for it, and Vercel said yes:
    waker_seen_at: Mapped[datetime | None]
    # The deployment whose alarm came back through the web service, the mark of the one on its way, and why that
    # couldn't be sent. The mark is a secret: whoever knows it can say that the alarm rang.
    rehearsed_by: Mapped[str | None] = mapped_column(String(100))
    rehearsal: Mapped[str | None] = mapped_column(String(200))
    rehearsal_problem: Mapped[str | None] = mapped_column(Text)
    # When the API last saved work for the worker; empty again once it sleeps.
    asked_at: Mapped[datetime | None]
    alarm_at: Mapped[datetime | None]  # asleep: when it's woken for the next thing that's due
    problem: Mapped[str | None] = mapped_column(Text)  # why the last attempt to wake it failed
