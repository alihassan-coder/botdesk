"""What every change to a local turn needs (ADR 0033, 0040): how people see it, its locks, its clock, and
letting go of it when its agent is gone. The rules are in `local_turn_service` (what the desktop and the run
do) and `local_turn_waits` (waiting and carrying on)."""

import uuid
from collections.abc import Sequence
from datetime import datetime, timedelta

from sqlalchemy import and_, exists, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import Settings
from src.core.database import as_utc, utcnow
from src.models import (
    Approval,
    Desktop,
    LocalTurn,
    Membership,
    Run,
    Task,
    ThreadParticipant,
    ToolExecution,
)
from src.models.desktop import LOCAL_AGENTS, OPEN_TURN_STATES
from src.runtime.tool_pipeline import finished_event
from src.schemas.desktop import LocalTurnView
from src.services import approval_service, thread_service
from src.services.run_event_service import RUN_EVENTS_CHANNEL, add_event

TURN_UPDATED = "local_turn_updated"
# How a turn's tool executions are told apart (the start of their `tool_call_id`).
OWN_STEP = "s"  # what the agent did with its own tools
QUESTION = "a"  # what it asked before doing it
BOTDESK_CALL = "t"  # its calls to BotDesk's tools (ADR 0036)
ENDED_STEP = "The turn ended before this step did."
CUT_OFF = "Cut off before it finished."
NOT_KNOWN = "It isn't known whether this was done. Check before you try again."
ENDED_CALL = "The turn ended before this was done, so it wasn't done."
REQUESTER_LEFT = "Whoever asked for this isn't in this chat any more, so it stopped."


# What people see of a turn


def turn_view(turn: LocalTurn, desktop_name: str | None, *, with_plan: bool = False) -> LocalTurnView:
    waits = turn.state in OPEN_TURN_STATES and turn.state != "working"
    return LocalTurnView(
        id=turn.id,
        state=turn.state,
        desktop_id=turn.desktop_id,
        desktop_name=desktop_name or "a computer that was unlinked",
        agent=turn.agent,
        agent_name=LOCAL_AGENTS.get(turn.agent, turn.agent),
        model=turn.model,
        detail=turn.detail,
        started_at=None if turn.state == "queued" else turn.started_at,
        waiting_reason=turn.waiting_reason if waits else None,
        waiting_since=(turn.waiting_since or turn.created_at) if waits else None,
        # Only what the agent said: a time BotDesk merely tries again at isn't a promise.
        resume_at=turn.resume_at if turn.state == "waiting_limit" and turn.resets_at else None,
        limits_used=turn.limits_used,
        requester_id=turn.requester_id,
        plan=turn.plan if with_plan else None,
    )


async def desktop_name_of(db: AsyncSession, desktop_id: uuid.UUID | None) -> str | None:
    return await db.scalar(select(Desktop.name).where(Desktop.id == desktop_id)) if desktop_id else None


async def announce(db: AsyncSession, turn: LocalTurn, desktop_name: str | None = None) -> None:
    """The turn's `local_turn_updated` event, in the caller's transaction."""
    name = desktop_name or await desktop_name_of(db, turn.desktop_id)
    view = turn_view(turn, name).model_dump(mode="json", by_alias=True)
    data = {"runId": str(turn.run_id), "botId": str(turn.bot_id) if turn.bot_id else None, "turn": view}
    add_event(db, org_id=turn.org_id, thread_id=turn.thread_id, run_id=turn.run_id, kind=TURN_UPDATED, data=data)


async def notify_desktop(db: AsyncSession, desktop_id: uuid.UUID) -> None:
    """Wake the desktop's waiting `next` call in other processes when the transaction commits (this
    process's waiting calls: `EventBus.announce(desktop_id)` after the commit)."""
    if db.get_bind().dialect.name == "postgresql":
        await db.execute(text(f"SELECT pg_notify('{RUN_EVENTS_CHANNEL}', :id)"), {"id": str(desktop_id)})


async def who_waits(db: AsyncSession, turn_id: uuid.UUID) -> list[uuid.UUID]:
    """Whom to wake when the turn changed: the people in its chat, and its desktop (event bus keys)."""
    row = (await db.execute(select(LocalTurn.thread_id, LocalTurn.desktop_id).where(LocalTurn.id == turn_id))).first()
    return [key for key in row if key is not None] if row else []


# Whom it works for: on their computer, with their plan and in their name, so only while they're in its chat

REQUESTER_IS_THERE = exists().where(
    ThreadParticipant.thread_id == LocalTurn.thread_id,
    ThreadParticipant.participant_type == "user",
    ThreadParticipant.participant_id == LocalTurn.requester_id,
    Membership.org_id == LocalTurn.org_id,
    Membership.user_id == LocalTurn.requester_id,
)


async def requester_is_there(db: AsyncSession, turn: LocalTurn) -> bool:
    """Whether whoever the turn is for is still in its chat, and in its organization: leaving stops their turns
    (`RunManager.requester_left`), and one that was missed does nothing more in their name."""
    return turn.requester_id is not None and await thread_service.can_follow(db, turn.thread_id, turn.requester_id)


async def open_turns_of(
    db: AsyncSession, *, org_id: uuid.UUID, user_id: uuid.UUID, thread_id: uuid.UUID | None
) -> list[uuid.UUID]:
    """The runs whose open turns are this member's, in one chat or (None) in all of the organization's."""
    query = select(LocalTurn.run_id).where(
        LocalTurn.org_id == org_id, LocalTurn.requester_id == user_id, LocalTurn.state.in_(OPEN_TURN_STATES)
    )
    if thread_id is not None:
        query = query.where(LocalTurn.thread_id == thread_id)
    return list(await db.scalars(query.order_by(LocalTurn.created_at, LocalTurn.id)))


# Locks: the run's row first, then the turn's. `key_share`: whoever saves an event of the run meanwhile (a decision)
# holds the chat's lock already, and only needs the run to exist. Waiting for that would be a deadlock.


async def lock_run(db: AsyncSession, run_id: uuid.UUID) -> Run | None:
    return await db.scalar(
        select(Run).where(Run.id == run_id).with_for_update(key_share=True).execution_options(populate_existing=True)
    )


async def locked(db: AsyncSession, turn_id: uuid.UUID) -> tuple[LocalTurn, Run] | None:
    """The turn and its run, both locked until the caller commits."""
    run_id = await db.scalar(select(LocalTurn.run_id).where(LocalTurn.id == turn_id))
    run = await lock_run(db, run_id) if run_id else None
    turn = await db.get(LocalTurn, turn_id, with_for_update=True, populate_existing=True)
    return (turn, run) if run is not None and turn is not None else None


# The clock: only working time counts (ADR 0040)


def last_heard(turn: LocalTurn) -> datetime:
    return as_utc(turn.last_event_at or turn.started_at or turn.created_at)


def most_work(settings: Settings) -> timedelta:
    """The longest a turn may work, with a margin for the app to stop it itself first."""
    return timedelta(seconds=settings.local_turn_max_seconds + settings.local_turn_lost_seconds)


async def worked_for(db: AsyncSession, turn: LocalTurn, now: datetime) -> timedelta:
    """How long the agent has worked on the turn: its earlier stretches, and the one going on."""
    return timedelta(seconds=turn.worked_seconds) + await _this_stretch(db, turn, now)


async def _this_stretch(db: AsyncSession, turn: LocalTurn, now: datetime) -> timedelta:
    """Since its desktop took it, without the time it waited for a person's answer or for a teammate. Waits
    that overlap count once."""
    began = as_utc(turn.started_at or turn.created_at)
    questions = await db.execute(
        select(Approval.created_at, Approval.decided_at).where(Approval.local_turn_id == turn.id)
    )
    tasks = await db.execute(select(Task.created_at, Task.finished_at).where(Task.parent_run_id == turn.run_id))
    waits = [
        (as_utc(since), min(as_utc(until), now) if until else now) for since, until in (*questions.all(), *tasks.all())
    ]
    waited, waited_until = timedelta(), began
    for since, until in sorted(waits):
        if until > waited_until:
            waited += until - max(since, waited_until)
            waited_until = until
    return max(now - began - waited, timedelta())


async def stop_the_clock(db: AsyncSession, turn: LocalTurn, at: datetime) -> timedelta:
    """The agent stopped working `at` this moment, for now: what it worked is kept for the next stretch.
    Returns how long this stretch was."""
    stretch = await _this_stretch(db, turn, at)
    turn.worked_seconds += int(stretch.total_seconds())
    turn.started_at = at  # counted: nothing before this moment counts again
    return stretch


def duration(seconds: int) -> str:
    if seconds % 60:
        return f"{seconds} seconds"
    if seconds >= 7200 and seconds % 3600 == 0:
        return f"{seconds // 3600} hours"
    minutes = seconds // 60
    return "1 minute" if minutes == 1 else f"{minutes} minutes"


# Waits


def begin_wait(turn: LocalTurn, reason: str | None, since: datetime) -> None:
    """It waits for this now. A wait that was going on for something else is over."""
    if turn.waiting_reason != reason:
        end_wait(turn, since)
    turn.waiting_reason, turn.waiting_since = reason, turn.waiting_since or since


# The reply says once that it waited for these. Not for an answer or a teammate: their cards in the chat say when.
SAID_AFTERWARDS = {"limit": "limit", "ask": "limit", "offline": "offline", "lost": "lost"}


def end_wait(turn: LocalTurn, at: datetime) -> None:
    """The turn doesn't wait any more; what it waited for is kept for its reply."""
    said = SAID_AFTERWARDS.get(turn.waiting_reason or "")
    if said is not None:
        since = as_utc(turn.waiting_since or turn.created_at)
        waited = {
            "reason": said,
            "agent": turn.agent,
            "desktopId": str(turn.desktop_id) if turn.desktop_id else None,
            "seconds": max(int((at - since).total_seconds()), 0),
        }
        turn.waited = [*(turn.waited or []), waited]
    turn.waiting_reason = turn.waiting_since = None


# Its agent is gone


async def end(
    db: AsyncSession, turn: LocalTurn, *, state: str, error: str | None = None, desktop_name: str | None = None
) -> None:
    """End an open turn (its run is locked): its questions nobody answered expire, its steps still going
    end with it, its calls that never started never will, and people see it ended."""
    now = utcnow()
    end_wait(turn, now)
    turn.state, turn.error, turn.finished_at, turn.resume_at = state, error, now, None
    await expire_questions(db, turn)
    await end_steps(db, turn, error=None if state == "succeeded" else ENDED_STEP)
    await settle_calls(db, turn)
    await announce(db, turn, desktop_name)


async def expire_questions(
    db: AsyncSession, turn: LocalTurn, approval_ids: Sequence[uuid.UUID] | None = None, *, why: str | None = None
) -> None:
    """Questions nobody answered expire (these, or all of the turn's), and people see them end, and `why` if it's
    said."""
    if approval_ids is None:
        pending = select(Approval.id).where(Approval.local_turn_id == turn.id, Approval.status == "pending")
        approval_ids = list(await db.scalars(pending))
    for approval_id in approval_ids:
        if await approval_service.expire(db, approval_id, why=why):
            view = await approval_service.view_by_id(db, approval_id)
            data = {"approval": approval_service.local_approval_json(view)}
            add_event(
                db, org_id=turn.org_id, thread_id=turn.thread_id, run_id=turn.run_id, kind="approval_decided", data=data
            )


async def end_steps(db: AsyncSession, turn: LocalTurn, *, error: str | None) -> None:
    """The agent's own steps still going ended with it: failed with `error`, or succeeded without one."""
    ended = {"status": "failed", "error": error} if error else {"status": "succeeded"}
    await db.execute(
        update(ToolExecution)
        .where(
            ToolExecution.run_id == turn.run_id,
            ToolExecution.status == "started",
            ToolExecution.tool_call_id.like(f"{OWN_STEP}:%"),
        )
        .values(**ended, finished_at=utcnow())
    )


async def settle_calls(db: AsyncSession, turn: LocalTurn) -> None:
    """The turn's calls to BotDesk's tools (ADR 0036) that nobody will ask about again: one approved but not
    started wasn't done; one that may have been done stays `unknown` (the turn told its agent, and no person
    has to answer for it). One running now saves its own end."""
    calls = await db.scalars(
        select(ToolExecution).where(
            ToolExecution.run_id == turn.run_id,
            ToolExecution.tool_call_id.like(f"{BOTDESK_CALL}:%"),
            or_(
                ToolExecution.status == "ready",
                and_(ToolExecution.status == "started", ToolExecution.error.is_not(None)),
            ),
        )
    )
    for call in calls.all():
        if call.status == "ready":
            call.error = ENDED_CALL
            data = finished_event(call.id, call.tool_name, error=ENDED_CALL)
            add_event(
                db, org_id=turn.org_id, thread_id=turn.thread_id, run_id=turn.run_id, kind="tool_finished", data=data
            )
        call.status, call.finished_at = "failed" if call.status == "ready" else "unknown", utcnow()
