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
    # An API that can wake the worker was here. Without one the worker never falls asleep.
    waker_seen_at: Mapped[datetime | None]
    # When the API last saved work for the worker; empty again once it sleeps.
    asked_at: Mapped[datetime | None]
    alarm_at: Mapped[datetime | None]  # asleep: when it's woken for the next thing that's due
    problem: Mapped[str | None] = mapped_column(Text)  # why the last attempt to wake it failed
