"""The away report, "While you were away": what a member's bots did since they were last here.

Everything comes from records (runs, `tool_executions`, files, tasks, approvals), never from what a
model says it did, and no model is called. A run counts as **done** only when a tool of it succeeded
at something; one that only replied is **answered**.

Whose: finished runs whose requester is this member (they asked, or their routine or trigger did), in
chats they are still in; approvals and runs needing attention that they may decide; their own routines.
So another member's direct chat never shows, not even to an owner.

**Since when.** `Membership.last_seen_at` moves only once the member has seen a report (the web says so
after it was on screen). The report they saw then stays for `VISIT`, so a reload doesn't empty it; the
next one starts where it was made. "Got it" puts it away at once. Before the first report: `FIRST_LOOK`.

Callers own the transaction.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from botdesk_plugin_sdk import show_hidden
from sqlalchemy import ColumnElement, and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import as_utc
from src.core.errors import NotFound
from src.models import (
    Approval,
    Connection,
    File,
    LocalTurn,
    Membership,
    Message,
    Routine,
    Run,
    Task,
    ThreadParticipant,
    ToolExecution,
)
from src.models.routine import RoutineRun
from src.plugins.platform import PLATFORM_PLUGIN_ID
from src.plugins.registry import ToolRegistry
from src.schemas.away import (
    AwayAction,
    AwayCheck,
    AwayCounts,
    AwayFile,
    AwayItem,
    AwayNext,
    AwayRepeat,
    AwayTask,
)
from src.services import approval_service, slash_command_service
from src.services.approval_service import ApprovalView
from src.services.away_actions import Did, ToolCount, describe
from src.services.run_service import ROUTINE_RUN_PART, TRIGGER_EVENT_PART
from src.services.thread_service import FILE_PART, text_of

FIRST_LOOK = timedelta(hours=24)
VISIT = timedelta(hours=1)
RUNS_READ = 200  # finished runs one report reads, the newest
SHOWN = 30  # of each list; the counts stay true
CHECKS_SHOWN = 20
NEXT_SHOWN = 5
TITLE_LENGTH = 140
REASON_LENGTH = 240
ROUTINE_NAME_LENGTH = 60
REPEAT_LENGTH = 1500  # the new-routine form gets the request in its address, which can't be endless
UNTITLED = "Something you asked in the chat"
MAYBE_HALF_DONE = "Something may have only half happened."


# Since when


@dataclass(frozen=True)
class Window:
    since: datetime
    first_visit: bool = False


def window(member: Membership, now: datetime) -> Window:
    """What the member's report covers now (see the module's "Since when")."""
    if member.last_seen_at is None:
        return Window(since=max(as_utc(member.created_at), now - FIRST_LOOK), first_visit=True)
    if member.previously_seen_at is not None and now - member.last_seen_at < VISIT:
        return Window(since=member.previously_seen_at)
    return Window(since=member.last_seen_at)


async def membership(db: AsyncSession, *, org_id: uuid.UUID, user_id: uuid.UUID, lock: bool = False) -> Membership:
    query = select(Membership).where(Membership.org_id == org_id, Membership.user_id == user_id)
    member = await db.scalar(query.with_for_update() if lock else query)
    if member is None:
        raise NotFound("Organization not found.")
    return member


def mark_seen(member: Membership, *, until: datetime, done: bool, now: datetime) -> None:
    """The member has seen the report made at `until`. Seen again during the same visit, nothing moves:
    the report keeps its start, and the next one begins where this one was made. `done`: they put it away."""
    until = min(as_utc(until), now)
    if member.last_seen_at is not None and until <= member.last_seen_at and not done:
        return
    if done:
        member.last_seen_at = max(until, member.last_seen_at or until)
        member.previously_seen_at = member.last_seen_at
        return
    if member.last_seen_at is not None and member.previously_seen_at is not None and now - member.last_seen_at < VISIT:
        return
    member.previously_seen_at = window(member, now).since
    member.last_seen_at = until


# The report


@dataclass(frozen=True)
class Report:
    since: datetime
    until: datetime
    first_visit: bool
    more: bool
    counts: AwayCounts
    done: list[AwayItem]
    failed: list[AwayItem]
    approvals: list[ApprovalView]
    checks: list[AwayCheck]
    next_up: list[AwayNext]

    @property
    def anything_new(self) -> bool:
        """Something happened since `since`, not only what was already waiting then."""
        waiting = [as_utc(view.approval.created_at) for view in self.approvals]
        waiting += [as_utc(check.asked_at) for check in self.checks]
        return bool(self.done or self.failed) or any(at > self.since for at in waiting)


async def report(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    user_id: uuid.UUID,
    since: datetime,
    first_visit: bool = False,
    now: datetime,
    registry: ToolRegistry,
) -> Report:
    runs = await _finished_runs(db, org_id=org_id, user_id=user_id, since=since, now=now)
    items = await _items(db, runs, registry)
    skipped = await _skipped_routines(db, org_id=org_id, user_id=user_id, since=since, now=now)
    done = [item for item in items if item.outcome in ("done", "answered")]
    failed = sorted([*(i for i in items if i.outcome == "failed"), *skipped], key=lambda i: i.at, reverse=True)
    approvals = await _approvals(db, org_id=org_id, user_id=user_id, registry=registry)
    checks = await _checks(db, org_id=org_id, user_id=user_id)
    # Work with proof first, then answers; each newest first.
    done.sort(key=lambda item: item.outcome != "done")
    return Report(
        since=since,
        until=now,
        first_visit=first_visit,
        more=len(runs) >= RUNS_READ,
        counts=AwayCounts(
            done=sum(item.outcome == "done" for item in done),
            answered=sum(item.outcome == "answered" for item in done),
            needs_you=len(approvals) + len(checks),
            failed=len(failed),
        ),
        done=done[:SHOWN],
        failed=failed[:SHOWN],
        approvals=approvals,
        checks=checks,
        next_up=await _next_up(db, org_id=org_id, user_id=user_id, now=now),
    )


def _in_chat(user_id: uuid.UUID, thread_id: Any) -> ColumnElement[bool]:
    return and_(
        ThreadParticipant.thread_id == thread_id,
        ThreadParticipant.participant_type == "user",
        ThreadParticipant.participant_id == user_id,
    )


@dataclass(frozen=True)
class Finished:
    """One finished run, with the message that started it and when the member last read its chat."""

    id: uuid.UUID
    parent_id: uuid.UUID | None
    bot_id: uuid.UUID
    thread_id: uuid.UUID
    ok: bool
    error: str | None
    created_at: datetime
    finished_at: datetime
    author_type: str | None
    parts: list[dict[str, Any]]
    last_read_at: datetime
    source: str = field(init=False)

    def __post_init__(self) -> None:
        kinds = {part.get("type") for part in self.parts}
        source = "bot"
        if ROUTINE_RUN_PART in kinds:
            source = "routine"
        elif TRIGGER_EVENT_PART in kinds:
            source = "trigger"
        elif self.author_type in ("user", None):  # None: the message has been deleted since
            source = "you"
        object.__setattr__(self, "source", source)


async def _finished_runs(
    db: AsyncSession, *, org_id: uuid.UUID, user_id: uuid.UUID, since: datetime, now: datetime
) -> list[Finished]:
    rows = await db.execute(
        select(
            Run.id,
            Run.parent_run_id,
            Run.bot_id,
            Run.thread_id,
            Run.status,
            Run.error,
            Run.created_at,
            Run.finished_at,
            Message.author_type,
            Message.parts,
            ThreadParticipant.last_read_at,
        )
        .join(ThreadParticipant, _in_chat(user_id, Run.thread_id))
        .outerjoin(Message, Message.id == Run.trigger_message_id)
        .where(
            Run.requester_id == user_id,
            Run.org_id == org_id,
            Run.finished_at > since,
            Run.finished_at <= now,
            Run.status.in_(("succeeded", "failed")),  # cancelled: a person stopped it, so they know
        )
        .order_by(Run.finished_at.desc(), Run.id)
        .limit(RUNS_READ)
    )
    return [
        Finished(
            id=row.id,
            parent_id=row.parent_run_id,
            bot_id=row.bot_id,
            thread_id=row.thread_id,
            ok=row.status == "succeeded",
            error=row.error,
            created_at=row.created_at,
            finished_at=row.finished_at,
            author_type=row.author_type,
            parts=row.parts or [],
            last_read_at=row.last_read_at,
        )
        for row in rows
    ]


async def _items(db: AsyncSession, runs: list[Finished], registry: ToolRegistry) -> list[AwayItem]:
    """One item per piece of work: a teammate's part (a handoff, or a mention) is folded into the run that
    asked for it when both succeeded; a part that failed stays an item of its own."""
    if not runs:
        return []
    ids = [run.id for run in runs]
    counts, files, tasks = await _tool_counts(db, ids), await _files(db, ids), await _tasks(db, ids)
    by_id = {run.id: run for run in runs}
    groups: dict[uuid.UUID, list[Finished]] = {}
    for run in runs:
        groups.setdefault(_root(run, by_id).id, []).append(run)
    items = []
    for root_id, group in groups.items():
        root = by_id[root_id]
        saved = [file for run in group for file in files.get(run.id, [])]
        did = describe((c for run in group for c in counts.get(run.id, [])), [f.path for f in saved], registry)
        if _already_known(root, did, runs):
            continue
        handed = [task for run in group for task in tasks.get(run.id, [])]
        items.append(_item(root, group, did, saved, handed))
    return items


def _root(run: Finished, by_id: dict[uuid.UUID, Finished]) -> Finished:
    while run.ok and run.parent_id and (parent := by_id.get(run.parent_id)) and parent.ok:
        run = parent
    return run


def _already_known(run: Finished, did: Sequence[Did], runs: list[Finished]) -> bool:
    """What the member got in person isn't news: an answer to their own message that they read in its chat,
    or a failure they saw there and carried on after. Work with something to show for it always stays (a
    chat left open on a screen counts as read)."""
    if run.source != "you":
        return False
    if run.ok:
        return not did and run.last_read_at >= run.finished_at
    return any(
        other.thread_id == run.thread_id and other.source == "you" and other.created_at > run.finished_at
        for other in runs
    )


def _item(
    root: Finished, group: list[Finished], did: list[Did], files: list[AwayFile], tasks: list[AwayTask]
) -> AwayItem:
    worked = any(not line.looked for line in did)
    title = _title(root, tasks)
    helpers = dict.fromkeys(run.bot_id for run in group if run.bot_id != root.bot_id)
    outcome = ("done" if worked else "answered") if root.ok else "failed"
    asked = text_of(root.parts).strip()
    # Worth repeating: the member's own words, and it used its tools (not small talk).
    repeatable = root.ok and root.source == "you" and bool(did) and _fits_a_routine(asked)
    return AwayItem(
        id=root.id,
        outcome=outcome,
        source=root.source,
        title=title,
        bot_id=root.bot_id,
        helper_bot_ids=list(helpers),
        thread_id=root.thread_id,
        at=max(run.finished_at for run in group),
        actions=[
            AwayAction(text=line.text, count=line.count, looked=line.looked, saved_files=line.saved_files)
            for line in did
        ],
        files=files,
        tasks=tasks,
        reason=None if root.ok else _one_line(root.error or "It stopped without saying why.", REASON_LENGTH),
        repeat=AwayRepeat(bot_id=root.bot_id, name=_one_line(asked, ROUTINE_NAME_LENGTH), instructions=asked)
        if repeatable
        else None,
    )


def _fits_a_routine(asked: str) -> bool:
    """A slash command means something only in its chat (/summarize), so it can't be a routine's instructions."""
    return 0 < len(asked) <= REPEAT_LENGTH and slash_command_service.parse(asked) is None


def _one_line(text: str, length: int) -> str:
    """Cut to fit, with hidden and reversing characters shown (a trigger's text comes from outside)."""
    line = show_hidden(" ".join(text.split()))
    return line if len(line) <= length else line[: length - 1].rstrip() + "…"


def _title(run: Finished, tasks: list[AwayTask]) -> str:
    """What it was: the routine's name, or the first of what was asked."""
    routine = next((part for part in run.parts if part.get("type") == ROUTINE_RUN_PART), None)
    if routine is not None:
        return _one_line(str(routine.get("name") or "A routine"), TITLE_LENGTH)
    handed = next((part for part in run.parts if part.get("type") == "handoff" and _for(part, run)), None)
    if handed is not None:
        return _one_line(str(handed.get("task") or ""), TITLE_LENGTH) or UNTITLED
    if text := text_of(run.parts).strip():
        return _one_line(text, TITLE_LENGTH)
    file = next((part for part in run.parts if part.get("type") == FILE_PART), None)
    return _one_line(str(file.get("path")), TITLE_LENGTH) if file else UNTITLED


def _for(part: dict[str, Any], run: Finished) -> bool:
    return str(part.get("toBotId")) == str(run.bot_id)


async def _tool_counts(db: AsyncSession, run_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[ToolCount]]:
    """Each run's successful calls, by tool, in the order each first happened."""
    rows = await db.execute(
        select(ToolExecution.run_id, ToolExecution.tool_name, ToolExecution.risk, func.count())
        .where(ToolExecution.run_id.in_(run_ids), ToolExecution.status == "succeeded")
        .group_by(ToolExecution.run_id, ToolExecution.tool_name, ToolExecution.risk)
        .order_by(func.min(ToolExecution.created_at), ToolExecution.tool_name)
    )
    counts: dict[uuid.UUID, list[ToolCount]] = {}
    for run_id, tool, risk, count in rows:
        counts.setdefault(run_id, []).append(ToolCount(tool, risk, count))
    return counts


async def _files(db: AsyncSession, run_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[AwayFile]]:
    """The files each run saved last (one a later run saved over is that run's)."""
    rows = await db.execute(
        select(File.run_id, File.id, File.bot_id, File.path).where(File.run_id.in_(run_ids)).order_by(File.path)
    )
    files: dict[uuid.UUID, list[AwayFile]] = {}
    for run_id, file_id, bot_id, path in rows:
        if run_id is None:
            continue  # never: the query asked for these runs' files
        files.setdefault(run_id, []).append(AwayFile(id=file_id, bot_id=bot_id, path=path))
    return files


async def _tasks(db: AsyncSession, run_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[AwayTask]]:
    rows = await db.execute(
        select(Task.parent_run_id, Task.id, Task.to_bot_id, Task.to_bot_name, Task.task, Task.status)
        .where(Task.parent_run_id.in_(run_ids))
        .order_by(Task.created_at, Task.id)
    )
    tasks: dict[uuid.UUID, list[AwayTask]] = {}
    for parent_id, task_id, bot_id, bot_name, task, status in rows:
        out = AwayTask(id=task_id, bot_id=bot_id, bot_name=bot_name, task=_one_line(task, TITLE_LENGTH), status=status)
        tasks.setdefault(parent_id, []).append(out)
    return tasks


async def _skipped_routines(
    db: AsyncSession, *, org_id: uuid.UUID, user_id: uuid.UUID, since: datetime, now: datetime
) -> list[AwayItem]:
    """The member's routines that were due and didn't start (over budget, the last run still going): one
    item each, with the latest reason and how many times."""
    rows = await db.execute(
        select(RoutineRun.id, RoutineRun.started_at, RoutineRun.reason, Routine.id, Routine.name, Routine.bot_id)
        .join(Routine, Routine.id == RoutineRun.routine_id)
        .where(
            Routine.org_id == org_id,
            Routine.created_by == user_id,
            RoutineRun.status == "skipped",
            RoutineRun.started_at > since,
            RoutineRun.started_at <= now,
        )
        .order_by(RoutineRun.started_at.desc())
        .limit(RUNS_READ)
    )
    items: dict[uuid.UUID, AwayItem] = {}
    for slot_id, started_at, reason, routine_id, name, bot_id in rows:
        if routine_id in items:
            items[routine_id].times += 1
            continue
        items[routine_id] = AwayItem(
            id=slot_id,
            outcome="skipped",
            source="routine",
            title=_one_line(name, TITLE_LENGTH),
            bot_id=bot_id,
            thread_id=None,
            at=started_at,
            reason=_one_line(reason or "It didn't start.", REASON_LENGTH),
        )
    return list(items.values())


# Needs you


def _not_anothers_account(user_id: uuid.UUID) -> ColumnElement[bool]:
    """A call on a member's own account waits for that member only (`approval_service.require_may_decide`)."""
    return or_(Connection.id.is_(None), ~and_(Connection.owner_kind == "member", Connection.owner_user_id != user_id))


async def _approvals(
    db: AsyncSession, *, org_id: uuid.UUID, user_id: uuid.UUID, registry: ToolRegistry
) -> list[ApprovalView]:
    """The approvals waiting for this member (one another member must decide isn't theirs to see to)."""
    waiting = await approval_service.list_approvals(db, org_id=org_id, user_id=user_id, status="pending")
    if not waiting:
        return []
    # The rules of `approval_service.decide`: a local agent's question is its computer's owner's, and what
    # the Manager does (`platform`) is up to whoever asked it.
    of_a_local_agent = Approval.local_turn_id.is_not(None)
    by_the_manager = Approval.tool_name.startswith(f"{PLATFORM_PLUGIN_ID}.")
    mine = or_(
        and_(of_a_local_agent, LocalTurn.requester_id == user_id),
        and_(~of_a_local_agent, or_(~by_the_manager, Run.requester_id == user_id)),
    )
    decidable = set(
        await db.scalars(
            select(Approval.id)
            .join(Run, Run.id == Approval.run_id)
            .outerjoin(Connection, Connection.id == Approval.connection_id)
            .outerjoin(LocalTurn, LocalTurn.id == Approval.local_turn_id)
            .where(Approval.id.in_([view.approval.id for view in waiting]), mine, _not_anothers_account(user_id))
        )
    )
    return [view for view in waiting if view.approval.id in decidable]


async def _checks(db: AsyncSession, *, org_id: uuid.UUID, user_id: uuid.UUID) -> list[AwayCheck]:
    """Runs waiting for a person to say whether a half-run tool call was done, that this member may answer
    (`run_service.resolve_attention`)."""
    rows = await db.execute(
        select(Run.id, Run.bot_id, Run.thread_id, Run.error, Run.created_at)
        .join(ThreadParticipant, _in_chat(user_id, Run.thread_id))
        .outerjoin(ToolExecution, and_(ToolExecution.run_id == Run.id, ToolExecution.status == "started"))
        .outerjoin(Connection, Connection.id == ToolExecution.connection_id)
        .where(Run.org_id == org_id, Run.status == "needs_attention", _not_anothers_account(user_id))
        .order_by(Run.created_at.desc())
        .limit(CHECKS_SHOWN)
    )
    return list(
        {
            row.id: AwayCheck(
                run_id=row.id,
                bot_id=row.bot_id,
                thread_id=row.thread_id,
                reason=_one_line(row.error or MAYBE_HALF_DONE, REASON_LENGTH),
                asked_at=row.created_at,
            )
            for row in rows
        }.values()
    )


# Next up


async def _next_up(db: AsyncSession, *, org_id: uuid.UUID, user_id: uuid.UUID, now: datetime) -> list[AwayNext]:
    """The member's routines still to come today (today where each routine's clock is)."""
    rows = await db.scalars(
        select(Routine)
        .where(
            Routine.org_id == org_id,
            Routine.created_by == user_id,
            Routine.enabled,
            Routine.bot_id.is_not(None),
            Routine.next_run_at > now,
            Routine.next_run_at <= now + timedelta(days=1),
        )
        .order_by(Routine.next_run_at)
        .limit(SHOWN)
    )
    return [
        AwayNext(
            routine_id=routine.id,
            bot_id=routine.bot_id,
            name=_one_line(routine.name, TITLE_LENGTH),
            at=routine.next_run_at,
            timezone=routine.timezone,
        )
        for routine in rows
        if routine.bot_id and routine.next_run_at and _is_today(routine.next_run_at, now, routine.timezone)
    ][:NEXT_SHOWN]


def _is_today(moment: datetime, now: datetime, timezone: str) -> bool:
    zone = ZoneInfo(timezone)
    return moment.astimezone(zone).date() == now.astimezone(zone).date()


# The daily email

EMAIL_LATE = timedelta(hours=3)  # a worker that was down sends it this late at most


def set_daily_email(member: Membership, minute: int | None, now: datetime) -> None:
    """Switched on, off, or moved to another time. The first one goes out the next time that minute comes."""
    if minute == member.daily_email_minute:
        return
    member.daily_email_minute = minute
    member.daily_email_handled_at = now if minute is not None else None


def last_slot(minute: int, now: datetime) -> datetime:
    """The latest moment at or before `now` that is `minute` minutes past midnight UTC."""
    slot = now.replace(hour=minute // 60, minute=minute % 60, second=0, microsecond=0)
    return slot if slot <= now else slot - timedelta(days=1)


async def emails_due(db: AsyncSession, now: datetime) -> list[tuple[uuid.UUID, uuid.UUID]]:
    """(organization, member) of each daily email whose time has come and that nobody has taken care of."""
    rows = await db.execute(
        select(
            Membership.org_id, Membership.user_id, Membership.daily_email_minute, Membership.daily_email_handled_at
        ).where(Membership.daily_email_minute.is_not(None))
    )
    return [(org_id, user_id) for org_id, user_id, minute, handled in rows if _is_due(minute, handled, now)]


def _is_due(minute: int | None, handled_at: datetime | None, now: datetime) -> bool:
    if minute is None:
        return False
    slot = last_slot(minute, now)
    return now - slot <= EMAIL_LATE and (handled_at is None or handled_at < slot)


async def take_email(db: AsyncSession, *, org_id: uuid.UUID, user_id: uuid.UUID, now: datetime) -> Membership | None:
    """Mark today's email as taken care of, once whoever else tries (so a send that fails isn't repeated).
    None: someone else took it, or the member switched it off meanwhile. The caller commits, then sends."""
    member = await db.scalar(
        select(Membership)
        .where(Membership.org_id == org_id, Membership.user_id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if member is None or member.daily_email_minute is None:
        return None
    if not _is_due(member.daily_email_minute, member.daily_email_handled_at, now):
        return None
    member.daily_email_handled_at = now
    return member


def email_window(member: Membership, now: datetime) -> datetime:
    """An email covers the last day, or since the member last saw the report if that's later."""
    day_ago = now - timedelta(days=1)
    return max(member.last_seen_at, day_ago) if member.last_seen_at else day_ago


async def stop_email(db: AsyncSession, *, org_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """Unsubscribe. A member who left meanwhile gets no email anyway."""
    await db.execute(
        update(Membership)
        .where(Membership.org_id == org_id, Membership.user_id == user_id)
        .values(daily_email_minute=None, daily_email_handled_at=None)
    )
