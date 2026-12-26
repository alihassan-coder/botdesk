"""A local turn waits and carries on, instead of failing (ADR 0040).

Three things stop a turn's work without ending it: its member's plan reaches its limit (`limit_reached`), its
desktop is away or goes quiet (`move_on`), or its agent only waits for a person or a teammate and its process is
ended (`park`). The turn stays open meanwhile and its run stays `waiting_desktop`: waiting is a row in the
database, with no worker, job or connection behind it. The minute's cron (`due`, `move_on`) and whoever decides
something (`settled`) put it back in the queue; its requester can hurry it (`carry_on`), or give it to another
model (`switch`).

Nothing is ever repeated blindly. A turn goes on only in its agent's own session, which holds what it did, with
BotDesk's record beside it. Without a session it starts again only when it's certain that it had changed
nothing; else it ends and says so.

The rules of `local_turn_service` hold here too: the run's row is locked first, then the turn's; callers commit,
then resume the runs they're handed and wake the chat and the desktop.
"""

import uuid
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from sqlalchemy import ColumnElement, and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import Settings
from src.core.database import as_utc, utcnow
from src.core.errors import BadRequest, Conflict
from src.models import Approval, Bot, Desktop, LocalTurn, Run, Task, ToolExecution
from src.models.desktop import LOCAL_AGENTS, OPEN_TURN_STATES, LocalAgentModel, parse_local_agent_model
from src.models.task import OPEN_TASK_STATUSES
from src.runtime.local_prompt import SEPARATOR, taken_over_text
from src.runtime.tool_pipeline import finished_event
from src.schemas.desktop import TurnLimit
from src.services import local_turn_core as core
from src.services import local_turn_record as record
from src.services import run_service, tool_execution_service
from src.services.desktop_service import ONLINE_SECONDS, BotInChat, is_online, ready_desktop
from src.services.run_event_service import add_event

RESET_MARGIN = timedelta(minutes=1)  # a limit's clock and ours aren't the same
# When the agent didn't say when its limit resets: try again this often, for this long.
UNKNOWN_RESET_RETRY = timedelta(hours=1)
UNKNOWN_RESET_GIVES_UP = timedelta(hours=24)
# No plan's limit lasts longer than a week. A reset beyond this is a mistake: as if it weren't known.
LONGEST_LIMIT = timedelta(days=8)
# An agent told to wait again before it worked this long never got a new window: the same wait goes on.
REAL_WORK = timedelta(minutes=1)
# How long it then waits before the next try: each time longer, and at the end every hour.
SAME_LIMIT_RETRIES = (timedelta(minutes=5), timedelta(minutes=15), timedelta(hours=1))
LIMITS_BEFORE_ASKING = 3  # it goes on by itself after two; at the third it asks first
# No tool may run longer. A call that says it's being made since before that isn't: whoever made it died.
LONGEST_CALL = timedelta(minutes=15)
MAX_CUT_OFFS = 8  # an agent (or its computer) that dies this often won't finish

NOT_WAITING = "This isn't waiting any more."
_HAS_BACKUP: ColumnElement[bool] = exists().where(Bot.id == LocalTurn.bot_id, Bot.backup_model_id != "")


def _names(turn: LocalTurn, desktop_name: str | None) -> tuple[str, str]:
    return LOCAL_AGENTS.get(turn.agent, turn.agent), desktop_name or "the computer"


# A plan's limit


async def limit_reached(db: AsyncSession, turn: LocalTurn, limit: TurnLimit, now: datetime) -> str | None:
    """The agent stopped because its member's plan is used up: the turn waits until that resets. Returns why it
    can't, for the turn to end with instead."""
    agent, _ = _names(turn, None)
    if turn.agent_session_id is None and await record.may_have_changed(db, turn):
        return (
            f"{agent}'s limit was reached, and it can't pick up where it left off. It had already changed things, so "
            "it won't be started again by itself. Check what it did, then ask again."
        )
    stretch = await core.stop_the_clock(db, turn, now)
    await core.end_steps(db, turn, error=core.CUT_OFF)
    same_wait = _limit_wait_goes_on(turn, stretch, now)
    since, again = same_wait or (now, 0)
    resets_at = as_utc(limit.resets_at) if limit.resets_at else None
    if resets_at is not None and resets_at > now + LONGEST_LIMIT:
        resets_at = None
    if now - since > (LONGEST_LIMIT if resets_at else UNKNOWN_RESET_GIVES_UP):
        return f"{agent}'s limit was still reached {core.duration(_whole_hours(now - since))} later."
    if same_wait is None:
        turn.limits_used += 1
    turn.state, turn.resets_at = "waiting_limit", resets_at
    soonest = now + (SAME_LIMIT_RETRIES[min(again, len(SAME_LIMIT_RETRIES)) - 1] if again else RESET_MARGIN)
    turn.resume_at = max(resets_at + RESET_MARGIN, soonest) if resets_at else now + UNKNOWN_RESET_RETRY
    asks = same_wait is None and turn.limits_used >= LIMITS_BEFORE_ASKING
    turn.waiting_reason, turn.waiting_since = "ask" if asks else "limit", since
    await core.announce(db, turn)
    return None


def _limit_wait_goes_on(turn: LocalTurn, stretch: timedelta, now: datetime) -> tuple[datetime, int] | None:
    """Since when it has waited for its limit, if it only came back to hear that it's still reached, and how
    often it has by now. The wait that seemed over goes on, then: of its earlier end only that count is kept."""
    waited = list(turn.waited or [])
    if not waited or waited[-1]["reason"] != "limit" or stretch >= REAL_WORK:
        return None
    last = waited.pop()
    again = 1 + (int(waited.pop()["again"]) if waited and "again" in waited[-1] else 0)
    turn.waited = [*waited, {**last, "seconds": 0, "again": again}]
    return now - stretch - timedelta(seconds=int(last["seconds"])), again


def _whole_hours(waited: timedelta) -> int:
    return round(waited.total_seconds() / 3600) * 3600


# Its agent ended because it only waited


def may_park(turn: LocalTurn, waiting_since: datetime, settings: Settings) -> bool:
    """Whether the app should end the agent that stands waiting for a person or a teammate since then: a process
    held for hours is a computer's memory, and is gone anyway once that sleeps."""
    waited = utcnow() - as_utc(waiting_since)
    known = turn.can_resume and turn.agent_session_id is not None
    return known and waited >= timedelta(seconds=settings.local_turn_park_seconds)


async def park(db: AsyncSession, turn: LocalTurn, now: datetime) -> None:
    """Its agent has ended, and goes on in its session once what it waits for is there (`settled`)."""
    await core.stop_the_clock(db, turn, now)
    await core.end_steps(db, turn, error=core.CUT_OFF)
    await _wait_parked(db, turn, now)


async def _wait_parked(db: AsyncSession, turn: LocalTurn, now: datetime) -> None:
    if await record.pending_question(db, turn):
        reason = "approval"
    else:
        reason = "teammate" if await record.open_task(db, turn) else "call"
    if turn.state == "parked" and turn.waiting_reason == reason:
        return
    turn.state, turn.resume_at = "parked", None
    core.begin_wait(turn, reason, now)
    await core.announce(db, turn)


async def parked_turn_of_task(db: AsyncSession, child_run_id: uuid.UUID) -> uuid.UUID | None:
    """The parked turn whose agent handed this run's work over, if any: it may go on now that it ended."""
    return await db.scalar(
        select(LocalTurn.id)
        .join(Task, Task.parent_run_id == LocalTurn.run_id)
        .where(Task.child_run_id == child_run_id, LocalTurn.state == "parked")
    )


# Nobody asks for what was decided meanwhile: its agent ended, or its computer is quiet.
WITHOUT_AN_AGENT = ("parked", "waiting_limit", "interrupted")


async def has_no_agent(db: AsyncSession, turn_id: uuid.UUID) -> bool:
    """The turn waits with no agent that would ask for what was decided (`local_tool_service.settle` does)."""
    state = await db.scalar(select(LocalTurn.state).where(LocalTurn.id == turn_id))
    return state in WITHOUT_AN_AGENT


async def waits_for_its_call(db: AsyncSession, turn: LocalTurn, now: datetime) -> None:
    """An approved call is about to be made for it: with nothing else to wait for, that's what people see."""
    if turn.state == "parked":
        await _wait_parked(db, turn, now)


async def settled(db: AsyncSession, turn: LocalTurn, now: datetime) -> None:
    """Something a parked turn waited for is there: with nothing left to wait for, it goes back in the queue."""
    if turn.state == "parked":
        await _go_on(db, turn, now)


async def _go_on(db: AsyncSession, turn: LocalTurn, now: datetime) -> Literal["queued", "parked", "later"]:
    """Back in the queue, unless its agent would only wait again: then it stays, or becomes, parked. `later`:
    one of its calls to BotDesk's tools is being made right now."""
    if await record.pending_question(db, turn) or await record.open_task(db, turn):
        await _wait_parked(db, turn, now)
        return "parked"
    unfinished = await _unfinished_calls(db, turn, now)
    if any(call.status == "ready" for call in unfinished):  # approved: it's made first, then it goes on
        await _wait_parked(db, turn, now)
        return "parked"
    if unfinished:
        return "later"
    core.end_wait(turn, now)
    turn.state, turn.resume_at = "queued", now  # in the queue since now
    turn.detail = None
    await core.announce(db, turn)
    if turn.desktop_id is not None:
        await core.notify_desktop(db, turn.desktop_id)
    return "queued"


async def _unfinished_calls(db: AsyncSession, turn: LocalTurn, now: datetime) -> list[ToolExecution]:
    """Its calls to BotDesk's tools still to be made, or being made. One whose maker died isn't: nobody can tell
    whether it was done, and its agent hears so."""
    calls = []
    for call in await record.unfinished_calls(db, turn):
        if call.status != "started" or as_utc(call.started_at or call.created_at) > now - LONGEST_CALL:
            calls.append(call)
            continue
        await tool_execution_service.note_unknown_outcome(db, call.id, error=core.NOT_KNOWN)
        data = finished_event(call.id, call.tool_name, error=core.NOT_KNOWN, status="unknown")
        add_event(db, org_id=turn.org_id, thread_id=turn.thread_id, run_id=turn.run_id, kind="tool_finished", data=data)
    return calls


# The cron's part


@dataclass(frozen=True)
class Moved:
    """What `move_on` leaves to its caller."""

    resume: Run | None = None  # the turn ended: its run goes on
    settle: bool = False  # it has no agent (any more), and perhaps an approved call still to be made
    left: uuid.UUID | None = None  # whoever asked for this run left its chat, and it wasn't stopped: stop it


NOTHING = Moved()


async def due(db: AsyncSession, settings: Settings, now: datetime) -> list[uuid.UUID]:
    """Open turns that may have to move on: nobody took them in time, their desktop went quiet, they worked too
    long, what they waited for may be there, or whoever asked left. `move_on` looks again, under their locks."""
    turn = LocalTurn
    offline = now - timedelta(hours=settings.local_turn_offline_hours)
    not_taken = now - timedelta(seconds=settings.local_turn_wait_seconds)
    silent = now - timedelta(seconds=settings.local_turn_lost_seconds)
    asks = exists().where(Approval.local_turn_id == turn.id, Approval.status == "pending")
    has_handed_off = exists().where(Task.parent_run_id == turn.run_id, Task.status.in_(OPEN_TASK_STATUSES))
    in_queue_since = func.coalesce(turn.resume_at, turn.created_at)
    query = (
        select(turn.id)
        .where(
            or_(
                and_(
                    turn.state == "queued",
                    or_(
                        and_(turn.waiting_reason.is_(None), in_queue_since <= not_taken),
                        turn.waiting_since <= offline,
                        and_(in_queue_since <= not_taken, _HAS_BACKUP),
                    ),
                ),
                and_(
                    turn.state == "working",
                    or_(
                        func.coalesce(turn.last_event_at, turn.started_at) <= silent,
                        and_(turn.started_at <= now - core.most_work(settings), ~asks, ~has_handed_off),
                        and_(turn.worked_seconds > 0, ~asks, ~has_handed_off),
                    ),
                ),
                and_(
                    turn.state == "interrupted",
                    or_(turn.waiting_since <= offline, and_(turn.waiting_since <= not_taken, _HAS_BACKUP)),
                ),
                and_(
                    turn.state == "waiting_limit",
                    or_(
                        and_(turn.waiting_reason == "limit", turn.resume_at <= now),
                        and_(
                            turn.waiting_reason == "ask",
                            turn.waiting_since <= now - timedelta(hours=settings.approval_expiry_hours),
                            turn.resume_at <= now,
                        ),
                    ),
                ),
                and_(turn.state == "parked", ~asks, ~has_handed_off),
                and_(turn.state.in_(OPEN_TURN_STATES), ~core.REQUESTER_IS_THERE),
            )
        )
        .order_by(turn.created_at)
        .limit(100)
    )
    return list(await db.scalars(query))


async def next_due(db: AsyncSession, settings: Settings, after: datetime) -> datetime | None:
    """When the clock next moves an open turn on (`move_on`), later than `after`. What moves one by other means (an
    answer, a computer that comes back) is a job or a change of the turn, which wakes the worker by itself."""
    turns = await db.execute(select(LocalTurn, _HAS_BACKUP).where(LocalTurn.state.in_(OPEN_TURN_STATES)))
    moments = [moment for turn, has_backup in turns for moment in _moments(turn, has_backup, settings)]
    # One that waits for a call goes on when its maker must have died (`_unfinished_calls`).
    moments += [since + LONGEST_CALL for since in await record.calls_going_on(db, WITHOUT_AN_AGENT)]
    return min((moment for moment in moments if moment > after), default=None)


def _moments(turn: LocalTurn, has_backup: bool, settings: Settings) -> list[datetime]:
    """Every time at which the clock may move this turn on. Also one that then turns out to change nothing, as when
    a backup model may not take over what already changed things: the later ones are here too."""
    offline = timedelta(hours=settings.local_turn_offline_hours)
    not_taken = timedelta(seconds=settings.local_turn_wait_seconds)
    moments: list[datetime | None] = []
    if turn.state == "queued":
        if turn.waiting_reason is None or has_backup:
            moments.append((turn.resume_at or turn.created_at) + not_taken)
        moments.append(turn.waiting_since and turn.waiting_since + offline)
    elif turn.state == "working":
        heard = turn.last_event_at or turn.started_at
        moments.append(heard and heard + timedelta(seconds=settings.local_turn_lost_seconds))
        if turn.started_at is not None:
            moments.append(turn.started_at + core.most_work(settings) - timedelta(seconds=turn.worked_seconds))
    elif turn.state == "interrupted" and turn.waiting_since is not None:
        moments += [turn.waiting_since + not_taken] if has_backup else []
        moments.append(turn.waiting_since + offline)
    elif turn.state == "waiting_limit" and turn.resume_at is not None:
        asked = turn.waiting_since if turn.waiting_reason == "ask" else None
        gives_up = asked and asked + timedelta(hours=settings.approval_expiry_hours)
        moments.append(max(turn.resume_at, gives_up) if gives_up else turn.resume_at)
    return [moment for moment in moments if moment is not None]


async def move_on(db: AsyncSession, turn_id: uuid.UUID, settings: Settings, now: datetime) -> Moved:
    """One turn of `due`, looked at again under its locks: it starts or stops waiting, or ends."""
    found = await core.locked(db, turn_id)
    if found is None:
        return NOTHING
    turn, run = found
    if turn.state in OPEN_TURN_STATES and not await core.requester_is_there(db, turn):
        return Moved(left=run.id)
    was = turn.state
    match was:
        case "queued":
            ended = await _not_taken(db, turn, settings, now)
        case "working":
            ended = await _still_working(db, turn, run, settings, now)
        case "interrupted":
            ended = await _still_away(db, turn, run, settings, now)
        case "waiting_limit":
            ended = await _limit_over(db, turn, settings, now)
        case "parked":
            return Moved(settle=True)
        case _:
            return NOTHING
    if ended:
        return Moved(resume=run if run.status == "waiting_desktop" else None)
    return Moved(settle=was == "working" and turn.state == "interrupted")


async def _not_taken(db: AsyncSession, turn: LocalTurn, settings: Settings, now: datetime) -> bool:
    """Its desktop didn't take it in time: the backup model does, or it waits for the desktop, up to a day."""
    queued_at = as_utc(turn.resume_at or turn.created_at)
    if queued_at > now - timedelta(seconds=settings.local_turn_wait_seconds):
        return False
    if await _backup_may_take_it(db, turn):
        return await _expire(db, turn, await _not_picked_up(db, turn, settings.local_turn_wait_seconds))
    if turn.waiting_reason != "offline":
        core.begin_wait(turn, "offline", queued_at)
        await core.announce(db, turn)
    if as_utc(turn.waiting_since or queued_at) > now - timedelta(hours=settings.local_turn_offline_hours):
        return False
    return await _expire(db, turn, await _not_picked_up(db, turn, settings.local_turn_offline_hours * 3600))


async def _not_picked_up(db: AsyncSession, turn: LocalTurn, seconds: int) -> str:
    desktop = await db.get(Desktop, turn.desktop_id) if turn.desktop_id else None
    _, name = _names(turn, desktop.name if desktop else None)
    hint = (
        "Is it on, with the botdesk command running?" if desktop and desktop.always_on else "Is the BotDesk app open?"
    )
    return f"{name} didn't pick this up in {core.duration(seconds)}. {hint}"


async def _expire(db: AsyncSession, turn: LocalTurn, error: str) -> bool:
    # One that had begun isn't as good as never made: whoever takes over hears what was done.
    await core.end(db, turn, state="failed" if turn.attempts else "expired", error=error)
    return True


async def _still_working(db: AsyncSession, turn: LocalTurn, run: Run, settings: Settings, now: datetime) -> bool:
    agent, desktop = _names(turn, await core.desktop_name_of(db, turn.desktop_id))
    if core.last_heard(turn) > now - timedelta(seconds=settings.local_turn_lost_seconds):
        if await core.worked_for(db, turn, now) < core.most_work(settings):
            return False
        limit = core.duration(settings.local_turn_max_seconds)
        await core.end(db, turn, state="failed", error=f"{agent} on {desktop} ran past its {limit} limit.")
        return True
    if not turn.can_resume:  # an app that wouldn't know the turn if it got it again
        _may_have_read(turn, run)
        await core.end(db, turn, state="failed", error=f"Lost contact with {desktop}.")
        return True
    heard = core.last_heard(turn)
    await core.stop_the_clock(db, turn, heard)
    turn.state = "interrupted"
    core.begin_wait(turn, "lost", heard)
    await core.announce(db, turn)
    return False


def _may_have_read(turn: LocalTurn, run: Run) -> None:
    """Contact with its agent was lost, so its last steps may never have reached us: whoever goes on, in its
    session or without, may hold what it read on the computer (ADR 0042)."""
    turn.has_read = run.has_read = True


async def _still_away(db: AsyncSession, turn: LocalTurn, run: Run, settings: Settings, now: datetime) -> bool:
    """Contact was lost in the middle: the backup model takes over soon, unless something had been changed. Else
    the turn waits for its desktop, up to a day."""
    since = as_utc(turn.waiting_since or core.last_heard(turn))
    too_long = since <= now - timedelta(hours=settings.local_turn_offline_hours)
    soon = since <= now - timedelta(seconds=settings.local_turn_wait_seconds)
    if not too_long and not (soon and await _backup_may_take_it(db, turn)):
        return False
    _, desktop = _names(turn, await core.desktop_name_of(db, turn.desktop_id))
    _may_have_read(turn, run)
    await core.end(db, turn, state="failed", error=f"Lost contact with {desktop}.")
    return True


async def _backup_may_take_it(db: AsyncSession, turn: LocalTurn) -> bool:
    now = await run_service.bot_now(db, turn.run_id)
    has_backup = now is not None and bool(now.backup_model_id)
    return has_backup and not (turn.attempts and await record.may_have_changed(db, turn))


async def _limit_over(db: AsyncSession, turn: LocalTurn, settings: Settings, now: datetime) -> bool:
    if turn.resume_at is None or as_utc(turn.resume_at) > now:
        return False
    if turn.waiting_reason != "ask":
        await _go_on(db, turn, now)
        return False
    if as_utc(turn.waiting_since or now) > now - timedelta(hours=settings.approval_expiry_hours):
        return False
    agent, _ = _names(turn, None)
    error = f"{agent}'s limit was reached {turn.limits_used} times, and nobody said whether to carry on."
    await core.end(db, turn, state="failed", error=error)
    return True


# The desktop's part


def back(turn: LocalTurn, now: datetime) -> bool:
    """Its desktop calls in again about a turn it had gone quiet on: the same agent still works on it. The time
    it was away doesn't count."""
    if turn.state != "interrupted":
        return False
    core.end_wait(turn, now)
    turn.state, turn.started_at, turn.last_event_at = "working", now, now
    return True


@dataclass(frozen=True)
class Taken:
    """What a desktop's `next` call found."""

    thread_id: uuid.UUID  # the chat whose turn changed
    turn: LocalTurn | None = None  # its turn, now `working`
    resume: Run | None = None  # a turn that couldn't go on ended: its run does
    settle: uuid.UUID | None = None  # a turn whose agent is gone waits for a call to be made first


async def take_next(
    db: AsyncSession, desktop_id: uuid.UUID, *, running: Collection[uuid.UUID] | None, asked_at: datetime
) -> Taken | None:
    """The oldest turn this desktop can work on, now `working`; or one that had to be dealt with first (ask
    again). Not those of a chat or an organization its owner has left: a turn carries the bot's instructions,
    memories and chat. Two calls never take the same turn.

    One that nobody has begun moves here from another computer of the same member that is off, if this is the
    one `ready_desktop` would choose now (ADR 0052). One that has begun never does: its session and files are
    there.

    `running`: the turns the app still runs an agent for, from an app that knows a turn may be handed to it
    again. A turn of this desktop that was `working` and isn't among them has lost its agent (the app was
    closed, or never got our answer), if nothing was heard of it since the app asked. `None`: an app from
    before that, which gets each turn once."""
    queued = LocalTurn.state == "queued"
    if running is None:
        mine = and_(queued, LocalTurn.attempts == 0)
    else:
        gone = and_(
            LocalTurn.state.in_(("working", "interrupted")),
            LocalTurn.can_resume.is_(True),
            func.coalesce(LocalTurn.last_event_at, LocalTurn.started_at) < asked_at,
        )
        mine = and_(LocalTurn.id.not_in(running), or_(queued, gone))
    this = await db.get(Desktop, desktop_id)
    can_do = [agent.get("id") for agent in this.agents if agent.get("status") == "ready"] if this else []
    elsewhere = and_(
        queued,
        LocalTurn.attempts == 0,
        LocalTurn.agent.in_(can_do),
        LocalTurn.desktop_id != desktop_id,
        LocalTurn.requester_id == (this.user_id if this else None),
        exists().where(
            Desktop.id == LocalTurn.desktop_id, Desktop.last_seen_at < utcnow() - timedelta(seconds=ONLINE_SECONDS)
        ),
    )
    ids = await db.scalars(
        select(LocalTurn.id)
        .where(or_(and_(LocalTurn.desktop_id == desktop_id, mine), elsewhere), core.REQUESTER_IS_THERE)
        # Its own first: however many wait for a computer that's off, they hold up nothing here.
        .order_by(LocalTurn.desktop_id != desktop_id, LocalTurn.created_at, LocalTurn.id)
        .limit(20)
    )
    for turn_id in ids.all():
        found = await core.locked(db, turn_id)
        if found is None:
            continue
        turn, run = found
        if turn.desktop_id != desktop_id and not await _moves_to(db, turn, desktop_id):
            continue
        if turn.state in ("working", "interrupted"):
            if running is None or not turn.can_resume or core.last_heard(turn) >= asked_at:
                continue
            taken = await _take_cut_off(db, turn, run)
            if taken is not None:
                return taken
        elif turn.state == "queued" and (running is not None or turn.attempts == 0):
            return await _take(db, turn, can_resume=running is not None)
    return None


async def _moves_to(db: AsyncSession, turn: LocalTurn, desktop_id: uuid.UUID) -> bool:
    """Whether a turn that waits for another computer goes to this one now: nobody has begun it, its own computer
    is off, and of the others this is the one that would get it. Then it does, with the whole chat."""
    if turn.state != "queued" or turn.attempts or turn.desktop_id is None or turn.requester_id is None:
        return False
    its_own = await db.get(Desktop, turn.desktop_id)
    if its_own is None or is_online(its_own) or turn.bot_id is None:
        return False
    local = LocalAgentModel(turn.agent, turn.model)
    chosen = await ready_desktop(db, turn.requester_id, local, BotInChat(turn.thread_id, turn.bot_id))
    if chosen is None or chosen.id != desktop_id:
        return False
    await _start_anew(db, turn, local, chosen)
    return True


async def _take(db: AsyncSession, turn: LocalTurn, *, can_resume: bool) -> Taken:
    now = utcnow()
    core.end_wait(turn, now)
    turn.state, turn.can_resume = "working", can_resume
    turn.attempts += 1
    turn.started_at = turn.taken_at = turn.last_event_at = now
    turn.resume_at = turn.resets_at = turn.reminded = None
    await core.announce(db, turn)
    return Taken(turn.thread_id, turn=turn)


async def _take_cut_off(db: AsyncSession, turn: LocalTurn, run: Run) -> Taken | None:
    """A turn whose agent is gone, for its app to go on with. Its last steps may never have reached us: it
    counts as having read this computer, and as having changed something unless its app was never heard of."""
    now, heard = utcnow(), core.last_heard(turn)
    if turn.taken_at is not None and heard <= as_utc(turn.taken_at):
        # The app never got it: it tells us before it starts an agent. As if it hadn't been taken.
        turn.attempts -= 1
        return await _take(db, turn, can_resume=True)
    if any(call.status == "started" for call in await _unfinished_calls(db, turn, now)):
        return None  # one of its calls is being made right now: ask again in a moment
    if turn.state == "working":
        await core.stop_the_clock(db, turn, heard)
    _may_have_read(turn, run)
    turn.cut_offs += 1
    await core.end_steps(db, turn, error=core.CUT_OFF)
    agent, desktop = _names(turn, await core.desktop_name_of(db, turn.desktop_id))
    error = None
    if turn.agent_session_id is None:
        error = (
            f"{agent} on {desktop} was cut off and can't pick up where it left off. It may have changed things "
            "already, so it wasn't started again. Check what it did, then ask again."
        )
    elif turn.cut_offs > MAX_CUT_OFFS:
        error = f"{agent} on {desktop} was cut off {turn.cut_offs} times before it could finish."
    if error is not None:
        await core.end(db, turn, state="failed", error=error)
        return Taken(turn.thread_id, resume=run if run.status == "waiting_desktop" else None)
    if turn.state == "working":
        core.begin_wait(turn, "lost", heard)
    if await _go_on(db, turn, now) == "parked":
        return Taken(turn.thread_id, settle=turn.id)
    return await _take(db, turn, can_resume=True)


# Its requester's part


async def carry_on(db: AsyncSession, run: Run, now: datetime) -> LocalTurn:
    """Its requester lets it use one more of their plan's windows: it goes on when the limit resets."""
    turn = await _waiting_turn(db, run)
    if turn.state != "waiting_limit" or turn.waiting_reason != "ask":
        raise Conflict(NOT_WAITING)
    turn.waiting_reason = "limit"
    if turn.resets_at is not None and turn.resume_at is not None and as_utc(turn.resume_at) > now:
        await core.announce(db, turn)
    else:  # it has reset, or nobody knows when it does: try
        await _go_on(db, turn, now)
    return turn


async def switch(db: AsyncSession, run: Run, *, model_id: str, now: datetime) -> tuple[LocalTurn, Run | None]:
    """Its requester gives a waiting turn to another model. Another model of the same agent goes on in its
    session. Another local agent starts anew, told what was done. For an API model the turn ends, and the run
    goes on with it (returned, to resume)."""
    turn = await _waiting_turn(db, run)
    if turn.state == "interrupted":
        _may_have_read(turn, run)
    local = parse_local_agent_model(model_id)
    if local is None:
        turn.switched_to = model_id
        agent, _ = _names(turn, None)
        await core.end(db, turn, state="failed", error=f"{agent} was waiting, so another model was chosen.")
        return turn, run if run.status == "waiting_desktop" else None
    chat = BotInChat(turn.thread_id, run.bot_id)
    desktop = await ready_desktop(db, turn.requester_id, local, chat) if turn.requester_id else None
    if desktop is None:
        raise BadRequest(f"None of your computers has {local.agent_name} ready. Choose another model.")
    if local.agent == turn.agent and desktop.id == turn.desktop_id and (turn.agent_session_id or not turn.attempts):
        turn.model = local.model
    else:
        await _start_anew(db, turn, local, desktop)
    if await _go_on(db, turn, now) == "later":
        raise Conflict("One of its actions is being done right now. Try again in a moment.")
    return turn, None


async def _start_anew(db: AsyncSession, turn: LocalTurn, local: LocalAgentModel, desktop: Desktop) -> None:
    """Another agent, or the same one on another computer, takes the turn, with the whole chat and what the last
    one did."""
    before, _ = _names(turn, None)
    await core.expire_questions(db, turn)  # the new one doesn't know them
    await core.end_steps(db, turn, error=core.CUT_OFF)
    done = await record.already_done(db, turn.run_id) if turn.attempts else []
    prompt = turn.full_prompt or turn.prompt
    if done:
        prompt = SEPARATOR.join([prompt, taken_over_text(f"{before} was waiting", done)])
    turn.prompt = turn.full_prompt = prompt
    turn.agent, turn.model, turn.desktop_id = local.agent, local.model, desktop.id
    turn.agent_session_id = turn.resume_session_id = turn.plan = None
    turn.attempts = turn.cut_offs = turn.limits_used = 0
    turn.can_resume = False


async def _waiting_turn(db: AsyncSession, run: Run) -> LocalTurn:
    turn_id = await db.scalar(select(LocalTurn.id).where(LocalTurn.run_id == run.id))
    found = await core.locked(db, turn_id) if turn_id else None
    if found is None or found[0].state not in OPEN_TURN_STATES or found[0].state == "working":
        raise Conflict(NOT_WAITING)
    return found[0]
