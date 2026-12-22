import uuid
from datetime import datetime
from typing import Literal

from pydantic import Field

from src.schemas.approval import ApprovalOut
from src.schemas.common import ApiModel


class AwayAction(ApiModel):
    """Something a run's tools really did, from their records: "Sent 3 emails"."""

    text: str
    count: int
    looked: bool  # it only read or searched
    saved_files: bool  # the item's `files` are what it saved


class AwayFile(ApiModel):
    id: uuid.UUID
    bot_id: uuid.UUID | None  # null: in the shared folder
    path: str


class AwayTask(ApiModel):
    """A task the run handed to a teammate."""

    id: uuid.UUID
    bot_id: uuid.UUID | None  # null once that bot was removed
    bot_name: str
    task: str
    status: Literal["queued", "working", "done", "failed", "cancelled"]


class AwayRepeat(ApiModel):
    """What the new-routine form starts with, for "Make this a routine"."""

    bot_id: uuid.UUID
    name: str
    instructions: str


class AwayItem(ApiModel):
    """One finished run. `outcome`: "done" when its tools did something, "answered" when it only replied
    (or only looked things up), "failed" with `reason`, or "skipped" for a routine that didn't start."""

    id: uuid.UUID  # the run's, or a skipped routine slot's
    outcome: Literal["done", "answered", "failed", "skipped"]
    source: Literal["you", "routine", "trigger", "bot"]
    title: str
    bot_id: uuid.UUID | None
    helper_bot_ids: list[uuid.UUID] = Field(default_factory=list)  # teammates whose work is counted here
    thread_id: uuid.UUID | None
    at: datetime
    actions: list[AwayAction] = Field(default_factory=list)
    files: list[AwayFile] = Field(default_factory=list)
    tasks: list[AwayTask] = Field(default_factory=list)
    reason: str | None = None
    times: int = 1  # how many slots of a routine were skipped, for the same reason
    repeat: AwayRepeat | None = None


class AwayCheck(ApiModel):
    """A run that needs attention: a tool may have half run, and a person says whether it was done."""

    run_id: uuid.UUID
    bot_id: uuid.UUID
    thread_id: uuid.UUID
    reason: str
    asked_at: datetime = Field(exclude=True)  # when the run started; for the daily email, not sent


class AwayNext(ApiModel):
    routine_id: uuid.UUID
    bot_id: uuid.UUID
    name: str
    at: datetime
    timezone: str


class AwayCounts(ApiModel):
    """The headline: true totals, even when a list is cut short."""

    done: int
    answered: int
    needs_you: int
    failed: int  # skipped routines too


class DailyEmailOut(ApiModel):
    """The report as a daily email. `available`: this server can send email. `minute`: the minute of the
    day (UTC) it goes out; null while it's off."""

    available: bool
    minute: int | None


class DailyEmailIn(ApiModel):
    minute: int | None = Field(ge=0, lt=24 * 60)


class AwayReportOut(ApiModel):
    """What the member's bots did from `since` until `until`, from the records of their runs."""

    since: datetime
    until: datetime  # send it back with `seen`: anything after it is in the next report
    first_visit: bool
    more: bool  # there were more finished runs than one report reads
    counts: AwayCounts
    done: list[AwayItem]
    failed: list[AwayItem]
    approvals: list[ApprovalOut]
    checks: list[AwayCheck]
    next_up: list[AwayNext]
    daily_email: DailyEmailOut


class SeenIn(ApiModel):
    until: datetime
    # "Got it": put this report away now, instead of keeping it for the rest of the visit.
    done: bool = False
