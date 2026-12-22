"""Local turns (ADR 0033): a run's model step, done by a local agent on its requester's own desktop.

A run whose model is `desktop:<agent>/<model>` hands its step to one of its requester's desktops
(`hand_over`) and waits (`waiting_desktop`). The desktop app takes the turn (`take_next`), streams what the
agent does (`add_events`: words become `message_delta`, steps become tool executions), asks before actions
the bot's security level doesn't allow by itself (`ask_permission`), calls BotDesk's tools
(`local_tool_service`, ADR 0036), and ends it (`finish`). Stopping the run or unlinking the desktop ends it too
(`run_ended`, `desktop_unlinked`). Whatever ends a turn hands back the run to resume, when it waits for it; the
graph then reads how the turn ended.

A turn whose plan ran out, whose desktop is away or went quiet waits and carries on instead of failing (ADR
0040): every minute `move_on` puts it back in the queue, keeps it waiting or gives it up, `take_next` hands it to
its desktop again, any word from its agent brings it back (`_heard_again`), and its requester can `switch` to
another model. It goes on by continuing the agent's own session, or not at all if it had changed something.

Every change to a turn locks its run's row first, then the turn's, then adds events (the chat's lock), so
a turn can't end twice and a run can't pause while its turn ends unseen. Callers commit, then resume the
runs they're handed and wake the chat (and the desktop, for a new turn).
"""

import hashlib
import json
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from botdesk_plugin_sdk import Egress, RiskClass
from sqlalchemy import ColumnElement, and_, exists, func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import Settings
from src.core.database import as_utc, utcnow
from src.core.errors import Conflict, NotFound
from src.models import Approval, Bot, Desktop, LocalTurn, Membership, Run, Task, ToolExecution, User
from src.models.desktop import (
    LOCAL_AGENTS,
    LOCAL_TOOL_PREFIX,
    OPEN_TURN_STATES,
    LocalAgentModel,
    parse_local_agent_model,
)
from src.models.task import OPEN_TASK_STATUSES
from src.runtime import policy
from src.runtime.local_prompt import (
    TurnContext,
    TurnLine,
    carry_on_prompt,
    dated,
    local_turn_prompt,
    taken_over_text,
    turn_instructions,
)
from src.runtime.plans import plan_part
from src.runtime.tool_pipeline import finished_event
from src.schemas.desktop import (
    LocalTurnOut,
    LocalTurnView,
    PermissionAnswer,
    PermissionAsk,
    PlanEvent,
    SessionEvent,
    StatusEvent,
    StepEvent,
    TextEvent,
    TurnBotOut,
    TurnEvent,
    TurnFinish,
    TurnLimit,
    resumable_session,
)
from src.services import (
    approval_service,
    organization_service,
    run_service,
    tool_execution_service,
    usage_service,
)
from src.services.run_event_service import RUN_EVENTS_CHANNEL, add_event

TURN_UPDATED = "local_turn_updated"
MAX_STEPS = 200  # steps kept as tool executions per turn; later ones are only announced
REPLY_CHARS = 200_000
NOT_FOUND = "This turn isn't for this computer."
NOT_WORKING = "This turn isn't being worked on any more."
NOT_A_MEMBER = "You aren't in this bot's organization any more, so it can't use its tools for you."
NOT_WAITING = "This isn't waiting any more."
SWITCHED = "Another model was chosen."
NOT_SAFE = (
    "It had already changed something and can't be continued, so it wasn't started again. Check what it did, then ask "
    "again."
)
ENDED_STEP = "The turn ended before this step did."
CUT_OFF = "Cut off before it finished."
ENDED_CALL = "The turn ended before this was done, so it wasn't done."
STEP_TRACE = "A local agent's own step: anything risky it asked about first."

MAX_ATTEMPTS = 8  # how often a turn may be taken before it gives up (ADR 0040)
MAX_RESET = timedelta(days=8)  # plans have weekly limits; a reset later than this isn't believed
STILL_THERE_SECONDS = 30  # longer than the app's heartbeat
REQUESTER_IS_A_MEMBER = exists().where(
    Membership.org_id == LocalTurn.org_id, Membership.user_id == LocalTurn.requester_id
)

# A permission question's kind → (risk class, egress) for the policy.
KIND_RISK: dict[str, tuple[RiskClass, Egress]] = {
    "read": ("read", "fixed"),
    "search": ("read", "fixed"),
    "think": ("read", "fixed"),
    "fetch": ("read", "open"),
    "edit": ("write-external", "fixed"),
    "move": ("write-external", "fixed"),
    "delete": ("destructive", "fixed"),
    "execute": ("destructive", "fixed"),
    "other": ("destructive", "fixed"),
}
# What puts something of this computer into the agent's hands: a file, a command's output, another tool's
# answer. An address can carry it out, so after one of these a fetch asks (ADR 0042).
READS_THE_COMPUTER = frozenset({"read", "search", "execute", "other"})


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
        started_at=turn.started_at,
        waiting_reason=turn.waiting_reason if waits else None,
        waiting_since=(turn.waiting_since or turn.created_at) if waits else None,
        resume_at=turn.resume_at if turn.state == "waiting_limit" else None,
        requester_id=turn.requester_id,
        plan=turn.plan if with_plan else None,
    )


async def _desktop_name(db: AsyncSession, desktop_id: uuid.UUID | None) -> str | None:
    return await db.scalar(select(Desktop.name).where(Desktop.id == desktop_id)) if desktop_id else None


async def _announce(db: AsyncSession, turn: LocalTurn, desktop_name: str | None = None) -> None:
    """The turn's `local_turn_updated` event, in the caller's transaction."""
    name = desktop_name or await _desktop_name(db, turn.desktop_id)
    view = turn_view(turn, name).model_dump(mode="json", by_alias=True)
    data = {"runId": str(turn.run_id), "botId": str(turn.bot_id) if turn.bot_id else None, "turn": view}
    add_event(db, org_id=turn.org_id, thread_id=turn.thread_id, run_id=turn.run_id, kind=TURN_UPDATED, data=data)


async def views_for_runs(db: AsyncSession, runs: Sequence[Run]) -> dict[uuid.UUID, LocalTurnView]:
    """For the runs waiting for a desktop: their turns, as a chat's run list shows them. One query."""
    waiting = [run.id for run in runs if run.status == "waiting_desktop"]
    if not waiting:
        return {}
    rows = await db.execute(
        select(LocalTurn, Desktop.name)
        .outerjoin(Desktop, Desktop.id == LocalTurn.desktop_id)
        .where(LocalTurn.run_id.in_(waiting))
    )
    return {turn.run_id: turn_view(turn, name, with_plan=True) for turn, name in rows}


async def notify_desktop(db: AsyncSession, desktop_id: uuid.UUID) -> None:
    """Wake the desktop's waiting `next` call in other processes when the transaction commits (this
    process's waiting calls: `EventBus.announce(desktop_id)` after the commit)."""
    if db.get_bind().dialect.name == "postgresql":
        await db.execute(text(f"SELECT pg_notify('{RUN_EVENTS_CHANNEL}', :id)"), {"id": str(desktop_id)})


# The run's side: handing the step over


@dataclass(frozen=True)
class NoDesktop:
    """Nobody's desktop can take the turn: why, in a sentence people can read."""

    reason: str


async def turn_of_run(db: AsyncSession, run_id: uuid.UUID) -> LocalTurn | None:
    return await db.scalar(
        select(LocalTurn).where(LocalTurn.run_id == run_id).execution_options(populate_existing=True)
    )


async def hand_over(
    db: AsyncSession,
    *,
    run_id: uuid.UUID,
    local: LocalAgentModel,
    history: Sequence[TurnLine],
    reply_message_id: uuid.UUID,
    context: TurnContext | None = None,
) -> LocalTurn | NoDesktop:
    """Make the run's turn, `queued`, on the requester's desktop that has the agent ready: the one seen most
    recently (online if any is). One turn per run: asking again returns it. With no such desktop, no turn.
    `context`: what the run knows besides the chat, for the agent's instructions."""
    run = await _lock_run(db, run_id)
    if run is None:
        raise NotFound("This run doesn't exist.")
    if existing := await turn_of_run(db, run_id):
        return existing
    bot = await db.get(Bot, run.bot_id)
    assert bot is not None  # a run goes with its bot
    requester = await db.get(User, run.requester_id) if run.requester_id else None
    desktop = await _ready_desktop(db, requester.id, local.agent) if requester else None
    if requester is None or desktop is None:
        who = f"{requester.name} has" if requester else "nobody in particular asked for this run, so there's"
        return NoDesktop(
            f"@{bot.handle} works through {local.agent_name} on the computer of whoever asks, and {who} no BotDesk "
            f"desktop app with {local.agent_name} ready. Set a backup model in the bot's settings to cover this."
        )
    session_id, after, has_read = await _session_to_continue(db, run, desktop.id, local.agent, history)
    turn = LocalTurn(
        id=uuid.uuid4(),
        org_id=run.org_id,
        run_id=run.id,
        thread_id=run.thread_id,
        bot_id=run.bot_id,
        desktop_id=desktop.id,
        requester_id=requester.id,
        agent=local.agent,
        model=local.model,
        state="queued",
        instructions=turn_instructions(
            name=bot.name, handle=bot.handle, person=requester.name, instructions=bot.instructions, context=context
        ),
        prompt=local_turn_prompt(history, handle=bot.handle, after_message_id=after),
        full_prompt=local_turn_prompt(history, handle=bot.handle) if session_id else None,
        resume_session_id=session_id,
        reply_message_id=reply_message_id,
        steps=0,
        has_read=has_read or run.has_read,
        created_at=utcnow(),
    )
    db.add(turn)
    await db.flush()
    await _announce(db, turn, desktop.name)
    await notify_desktop(db, desktop.id)
    return turn


async def _ready_desktop(db: AsyncSession, user_id: uuid.UUID, agent: str) -> Desktop | None:
    """The member's desktop to hand a turn for `agent` to: of those whose last report has it ready, the
    one seen most recently. That's an online one when any is online; else the newest, which the turn
    waits for."""
    desktops = await db.scalars(
        select(Desktop)
        .where(Desktop.user_id == user_id)
        .order_by(Desktop.last_seen_at.desc().nulls_last(), Desktop.created_at.desc())
    )
    for desktop in desktops:
        if any(a.get("id") == agent and a.get("status") == "ready" for a in desktop.agents):
            return desktop
    return None


async def _session_to_continue(
    db: AsyncSession, run: Run, desktop_id: uuid.UUID, agent: str, history: Sequence[TurnLine]
) -> tuple[str | None, str | None, bool]:
    """The agent session this chat's previous turn left (same bot, agent and desktop), the message that
    turn answered, so the agent reads only what came after it, and whether the session has read something
    on the computer (it still knows it). Only while that message is still in what the run reads: after
    /new, or long after, the agent starts a fresh session."""
    row = (
        await db.execute(
            select(LocalTurn.agent_session_id, Run.trigger_message_id, LocalTurn.has_read)
            .join(Run, Run.id == LocalTurn.run_id)
            .where(
                LocalTurn.thread_id == run.thread_id,
                LocalTurn.bot_id == run.bot_id,
                LocalTurn.agent == agent,
                LocalTurn.desktop_id == desktop_id,
                LocalTurn.state == "succeeded",
                LocalTurn.agent_session_id.is_not(None),
                LocalTurn.run_id != run.id,
            )
            .order_by(LocalTurn.created_at.desc())
            .limit(1)
        )
    ).first()
    if row is None or row.trigger_message_id is None:
        return None, None, False
    trigger = str(row.trigger_message_id)
    if trigger not in {line.message_id for line in history[:-1]}:
        return None, None, False
    return row.agent_session_id, trigger, row.has_read


@dataclass(frozen=True)
class TurnResult:
    """How a turn ended, as the run reads it when it resumes."""

    state: str
    reply: str
    error: str | None
    tainted: bool  # the run read outside content meanwhile (an allowed fetch, a tool's answer)
    plan: list[dict[str, str]]  # as last shown, for the reply to keep
    switched_to: str | None  # the API model its requester chose instead


async def result_of(db: AsyncSession, run_id: uuid.UUID) -> TurnResult | None:
    """The run's turn once it has ended; None while it's open (or there is none)."""
    row = (
        await db.execute(
            select(
                LocalTurn.state,
                LocalTurn.reply,
                LocalTurn.error,
                LocalTurn.agent,
                LocalTurn.plan,
                LocalTurn.switched_to,
                Run.tainted,
            )
            .join(Run, Run.id == LocalTurn.run_id)
            .where(LocalTurn.run_id == run_id)
        )
    ).first()
    if row is None or row.state in OPEN_TURN_STATES:
        return None
    reply = (row.reply or "").strip() or f"{LOCAL_AGENTS.get(row.agent, row.agent)} finished without a reply."
    return TurnResult(
        state=row.state,
        reply=reply,
        error=row.error,
        tainted=row.tainted,
        plan=row.plan or [],
        switched_to=row.switched_to,
    )


async def already_done(db: AsyncSession, run_id: uuid.UUID) -> list[str]:
    """For whoever takes over from the turn's agent: what it did that mustn't be done twice, oldest first, one
    line each. Its steps on the computer, and its calls to BotDesk's tools with what came of them (a failed one
    may still have been done). Reads are left out."""
    called = and_(ToolExecution.tool_call_id.like(f"{BOTDESK_CALL}:%"), ToolExecution.started_at.is_not(None))
    stepped = ToolExecution.tool_call_id.like(f"{OWN_STEP}:%")
    return [
        _done_line(call, task)
        for call, task in await _calls(db, run_id, ToolExecution.risk != "read", or_(called, stepped))
    ]


async def record_of_calls(db: AsyncSession, run_id: uuid.UUID) -> list[str]:
    """For the turn's own agent when it carries on: every call it made to BotDesk's tools, oldest first, with its
    outcome. Its session has its own steps, but not the answers that never reached it."""
    ours = ToolExecution.tool_call_id.like(f"{BOTDESK_CALL}:%")
    return [_done_line(call, task) for call, task in await _calls(db, run_id, ours)]


async def _calls(
    db: AsyncSession, run_id: uuid.UUID, *which: ColumnElement[bool]
) -> list[tuple[ToolExecution, Task | None]]:
    """The run's latest `DONE_LINES` calls of these, oldest first, each with the task it handed over."""
    rows = await db.execute(
        select(ToolExecution, Task)
        .outerjoin(
            Task, and_(Task.parent_run_id == ToolExecution.run_id, Task.tool_call_id == ToolExecution.tool_call_id)
        )
        .where(ToolExecution.run_id == run_id, *which)
        .order_by(ToolExecution.created_at.desc(), ToolExecution.id)
        .limit(DONE_LINES)
    )
    return [(call, task) for call, task in reversed(rows.all())]


def _done_line(call: ToolExecution, task: Task | None) -> str:
    if call.tool_name.startswith(LOCAL_TOOL_PREFIX):
        how = {"succeeded": "done", "failed": "it failed, or was cut off"}.get(call.status, "not finished")
        return f"{call.args.get('title') or call.tool_name}: {how}"
    return f"{call.tool_name} {json.dumps(call.args, ensure_ascii=False)[:DONE_ARGS_CHARS]}: {_came_of(call, task)}"


def _came_of(call: ToolExecution, task: Task | None) -> str:
    if task is not None and task.status in OPEN_TASK_STATUSES:
        return "the teammate hasn't finished, and stops when you end your reply"
    if task is not None:
        return f"done, with this answer: {(task.result or '')[:DONE_RESULT_CHARS]}" if task.result else task.status
    match call.status:
        case "succeeded":
            return "done"
        case "denied":
            return "denied, so it wasn't done"
        case "failed" if call.error:
            return f"failed: {call.error}"
        case "waiting_approval" | "ready":
            return "not done yet"
        case _:
            return "unknown: it started, and nobody can tell whether it was done"


async def resume_answer(db: AsyncSession, run_id: uuid.UUID) -> dict[str, Any] | None:
    """What a run waiting for its desktop resumes with: how its turn ended. None while it's still open."""
    result = await result_of(db, run_id)
    if result is None:
        return None if await turn_of_run(db, run_id) else {"state": "gone"}
    return {"state": result.state}


async def has_ended(db: AsyncSession, run_id: uuid.UUID) -> bool:
    """The run's turn ended already (a desktop can end it before the run has paused for it)."""
    state = await db.scalar(select(LocalTurn.state).where(LocalTurn.run_id == run_id))
    return state is not None and state not in OPEN_TURN_STATES


async def run_ended(db: AsyncSession, run_id: uuid.UUID) -> None:
    """The run ended (stopped, or failed some other way): its turn, if still open, is cancelled, and the
    desktop app is told to stop at its next call."""
    turn = await db.scalar(select(LocalTurn).where(LocalTurn.run_id == run_id, LocalTurn.state.in_(OPEN_TURN_STATES)))
    if turn is not None:
        await _end(db, turn, state="cancelled")


# The desktop's side


async def take_next(db: AsyncSession, desktop_id: uuid.UUID, settings: Settings) -> LocalTurn | None:
    """The oldest turn waiting for this desktop, now `working`: one queued for it, or one of its own that was
    interrupted and whose agent is gone. Turns past their wait are left to expire, and so are those of an
    organization its owner has left: a turn carries the bot's instructions, memories and chat. Two calls never
    take the same turn. The caller commits, also without a turn."""
    now = utcnow()
    fresh_after = now - timedelta(seconds=settings.local_turn_wait_seconds)
    since = func.coalesce(LocalTurn.waiting_since, LocalTurn.created_at)
    in_time = or_(LocalTurn.waiting_reason == "offline", since > fresh_after)
    waiting = await db.execute(
        select(LocalTurn.id, LocalTurn.run_id)
        .where(
            LocalTurn.desktop_id == desktop_id,
            REQUESTER_IS_A_MEMBER,
            or_(and_(LocalTurn.state == "queued", in_time), LocalTurn.state == "interrupted"),
        )
        .order_by(LocalTurn.created_at, LocalTurn.id)
        .limit(10)
    )
    for turn_id, run_id in waiting.all():
        await _lock_run(db, run_id)
        turn = await db.get(LocalTurn, turn_id, with_for_update=True, populate_existing=True)
        if turn is None or turn.state not in ("queued", "interrupted"):
            continue
        if turn.state == "interrupted" and not _agent_is_gone(turn, now):
            continue
        took = await db.scalar(
            update(LocalTurn)
            .where(LocalTurn.id == turn_id, LocalTurn.state == turn.state)
            .values(state="working")
            .returning(LocalTurn.id)
            .execution_options(synchronize_session=False)
        )
        if took is None:
            continue
        if turn.state == "interrupted" or turn.attempts > 0:
            await _pick_up_again(db, turn)
        turn.state, turn.attempts, turn.detail = "working", turn.attempts + 1, None
        turn.started_at = turn.last_event_at = now
        _stop_waiting(turn)
        await _announce(db, turn)
        return turn
    return None


def _agent_is_gone(turn: LocalTurn, now: datetime) -> bool:
    """Whether an interrupted turn may be started again by its desktop. The first time the app asks for work
    after the silence, its agent may well still run (the computer slept): the app is given a moment to say
    so. `resume_at` holds when that moment is over; any word about the turn makes it `working` again."""
    if turn.resume_at is None:
        turn.resume_at = now + timedelta(seconds=STILL_THERE_SECONDS)
        return False
    return as_utc(turn.resume_at) <= now


async def _pick_up_again(db: AsyncSession, turn: LocalTurn) -> None:
    """A turn that was worked on before: its agent continues its own session, told why it stopped and what its
    calls came to. Without a session it starts over: it had done nothing but read, and keep notes in BotDesk."""
    limit = turn.state == "queued"  # an interrupted one was cut off; a queued one waited for its plan
    if turn.state == "interrupted":
        await _let_go(db, turn, step_error=CUT_OFF)
    done = await record_of_calls(db, turn.run_id)
    turn.full_prompt = turn.full_prompt or turn.prompt
    if turn.agent_session_id is not None:
        turn.resume_session_id, turn.prompt = turn.agent_session_id, carry_on_prompt("limit" if limit else "lost", done)
    elif done:
        turn.resume_session_id = None
        turn.prompt = f"{turn.full_prompt}\n\n{taken_over_text(CUT_OFF, done)}"
    if turn.reply and not turn.reply[-1].isspace():
        _say(db, turn, ["\n\n"])


def _stop_waiting(turn: LocalTurn) -> None:
    turn.waiting_reason = turn.waiting_since = turn.resume_at = None


async def turn_out(db: AsyncSession, turn: LocalTurn, settings: Settings) -> LocalTurnOut:
    bot = await db.get(Bot, turn.bot_id) if turn.bot_id else None
    now = await run_service.bot_now(db, turn.run_id)
    return LocalTurnOut(
        id=turn.id,
        run_id=turn.run_id,
        org_id=turn.org_id,
        thread_id=turn.thread_id,
        bot=TurnBotOut(id=turn.bot_id, name=bot.name if bot else "A bot", handle=bot.handle if bot else "bot"),
        agent=turn.agent,
        model=turn.model,
        instructions=dated(turn.instructions, utcnow()),
        prompt=turn.prompt,
        resume_session_id=turn.resume_session_id,
        security_level=now.security_level if now else "read-only",
        max_seconds=settings.local_turn_max_seconds,
        created_at=turn.created_at,
    )


async def who_waits(db: AsyncSession, turn_id: uuid.UUID) -> list[uuid.UUID]:
    """Whom to wake when the turn changed: the people in its chat, and its desktop (event bus keys)."""
    row = (await db.execute(select(LocalTurn.thread_id, LocalTurn.desktop_id).where(LocalTurn.id == turn_id))).first()
    return [key for key in row if key is not None] if row else []


async def thread_of(db: AsyncSession, desktop_id: uuid.UUID, turn_id: uuid.UUID) -> uuid.UUID:
    """The chat of this desktop's turn. Another desktop's turn is not found."""
    thread_id = await db.scalar(
        select(LocalTurn.thread_id).where(LocalTurn.id == turn_id, LocalTurn.desktop_id == desktop_id)
    )
    if thread_id is None:
        raise NotFound(NOT_FOUND)
    return thread_id


async def _desktops_turn(db: AsyncSession, desktop_id: uuid.UUID, turn_id: uuid.UUID) -> tuple[LocalTurn, Run]:
    """This desktop's turn and its run, both locked (the run first). Another desktop's turn is not found."""
    found = await db.scalar(select(LocalTurn.run_id).where(LocalTurn.id == turn_id, LocalTurn.desktop_id == desktop_id))
    if found is None:
        raise NotFound(NOT_FOUND)
    run = await _lock_run(db, found)
    turn = await db.scalar(
        select(LocalTurn).where(LocalTurn.id == turn_id).with_for_update().execution_options(populate_existing=True)
    )
    if run is None or turn is None:
        raise NotFound(NOT_FOUND)
    if turn.state == "interrupted":
        await _heard_again(db, turn)
    return turn, run


async def _heard_again(db: AsyncSession, turn: LocalTurn) -> None:
    """An interrupted turn whose agent was only out of reach: it carries on, whatever the app asks first. The
    time it was away doesn't count as working time."""
    turn.state, turn.started_at, turn.last_event_at = "working", (now := utcnow()), now
    _stop_waiting(turn)
    await _announce(db, turn)


def _last_heard(turn: LocalTurn) -> datetime:
    return as_utc(turn.last_event_at or turn.started_at or turn.created_at)


async def working_turn(db: AsyncSession, desktop_id: uuid.UUID, turn_id: uuid.UUID) -> tuple[LocalTurn, Run]:
    """This desktop's turn while it may use BotDesk's tools, and its run, both locked until the caller
    commits: nothing ends the turn meanwhile. Not once it ended or its run was stopped, nor for someone
    who left the organization: their computer keeps its token, not the bot's accounts."""
    turn, run = await _desktops_turn(db, desktop_id, turn_id)
    if turn.state != "working" or run.stop_requested or run.status not in ("running", "waiting_desktop"):
        raise Conflict(NOT_WORKING)
    member = turn.requester_id and await organization_service.get_membership(
        db, org_id=turn.org_id, user_id=turn.requester_id
    )
    if not member:
        raise Conflict(NOT_A_MEMBER)
    return turn, run


async def add_events(db: AsyncSession, desktop_id: uuid.UUID, turn_id: uuid.UUID, events: Sequence[TurnEvent]) -> bool:
    """What the agent did since the last call (none: a heartbeat). True when the app must stop the agent:
    the run was stopped (told once; after that the turn isn't working, 409)."""
    turn, run = await _desktops_turn(db, desktop_id, turn_id)
    now = utcnow()
    if turn.state == "cancelled" and _not_told_yet(turn):
        turn.last_event_at = now  # told: from now on, 409
        return True
    if turn.state != "working":
        raise Conflict(NOT_WORKING)
    if run.stop_requested or run.status not in ("running", "waiting_desktop"):
        await _end(db, turn, state="cancelled")
        turn.last_event_at = utcnow()
        return True
    turn.last_event_at = now
    words: list[str] = []
    for event in events:
        if isinstance(event, TextEvent):
            words.append(event.text)
            continue
        _say(db, turn, words)
        words = []
        if isinstance(event, StepEvent):
            await _step(db, turn, event)
        elif isinstance(event, StatusEvent):
            turn.detail = event.text[:200]
            await _announce(db, turn)
        elif isinstance(event, PlanEvent):
            _show_plan(db, turn, event)
        elif isinstance(event, SessionEvent):
            turn.agent_session_id = resumable_session(event.id) or turn.agent_session_id
    _say(db, turn, words)
    return False


def _not_told_yet(turn: LocalTurn) -> bool:
    """A cancelled turn whose desktop hasn't called since: its next events call is told to stop."""
    if turn.finished_at is None:
        return False
    return turn.last_event_at is None or as_utc(turn.last_event_at) <= as_utc(turn.finished_at)


def _say(db: AsyncSession, turn: LocalTurn, words: list[str]) -> None:
    """The agent's words so far go into the reply and to the chat, as one `message_delta`."""
    room = REPLY_CHARS - len(turn.reply or "")
    said = "".join(words)[: max(room, 0)]
    if not said:
        return
    turn.reply = (turn.reply or "") + said
    data = {"messageId": str(turn.reply_message_id), "botId": str(turn.bot_id), "text": said}
    add_event(db, org_id=turn.org_id, thread_id=turn.thread_id, run_id=turn.run_id, kind="message_delta", data=data)


# What a tool call id starts with: the agent's own steps, its questions, its calls to BotDesk's tools.
OWN_STEP, QUESTION, BOTDESK_CALL = "s", "a", "t"
PLAN_STATUS = {"pending": "pending", "in_progress": "in_progress", "completed": "done"}
# When a backup model hears what was already done: how much of a call's arguments, and of a teammate's answer.
DONE_ARGS_CHARS = 500
DONE_RESULT_CHARS = 2_000
DONE_LINES = 100
MAX_TOKENS = 2_147_483_647  # the largest INTEGER Postgres keeps


def _show_plan(db: AsyncSession, turn: LocalTurn, event: PlanEvent) -> None:
    """The agent's plan as the reply's checklist, as `update_plan` shows a model's."""
    tidy = [{"step": " ".join(step.text.split()), "status": PLAN_STATUS[step.status]} for step in event.steps]
    plan = [step for step in tidy if step["step"]]
    if plan == (turn.plan or []):
        return
    turn.plan = plan
    data = {"messageId": str(turn.reply_message_id), "botId": str(turn.bot_id), "part": plan_part(plan)}
    add_event(db, org_id=turn.org_id, thread_id=turn.thread_id, run_id=turn.run_id, kind="plan_updated", data=data)


def _call_id(prefix: str, agent_id: str) -> str:
    """A tool call id for one of the turn's steps or questions, unique in its run (≤ 120 characters)."""
    call_id = f"{prefix}:{agent_id}"
    return call_id if len(call_id) <= 120 else f"{prefix}:{hashlib.sha256(agent_id.encode()).hexdigest()}"


def botdesk_call_id(call_id: str) -> str:
    """The tool call id of a call to one of BotDesk's tools (ADR 0036): `call_id` is the desktop app's."""
    return f"{BOTDESK_CALL}:{hashlib.sha256(call_id.encode()).hexdigest()}"


def _tool_name(agent: str, tool: str) -> str:
    return f"{LOCAL_TOOL_PREFIX}{agent}.{tool.strip() or 'other'}"


async def _step(db: AsyncSession, turn: LocalTurn, event: StepEvent) -> None:
    """One step of the agent: a tool execution (the first `MAX_STEPS` of the turn), `started` until it
    succeeds or fails, announced as `tool_started` and `tool_finished`."""
    tool = _tool_name(turn.agent, event.tool or event.kind)
    kind = event.kind if event.kind in KIND_RISK else "other"
    risk = KIND_RISK[kind][0]
    if kind in READS_THE_COMPUTER:
        turn.has_read = True
    execution_id = uuid.uuid5(turn.id, event.id)
    args = {"title": event.title}
    row = await db.get(ToolExecution, execution_id)
    new = row is None
    if row is None and turn.steps < MAX_STEPS:
        now = utcnow()
        row = ToolExecution(
            id=execution_id,
            org_id=turn.org_id,
            run_id=turn.run_id,
            tool_call_id=_call_id(OWN_STEP, event.id),
            tool_name=tool,
            status="started",
            risk=risk,
            decision="auto",
            decision_trace=STEP_TRACE,
            args=args,
            args_hash=tool_execution_service.args_hash(args),
            created_at=now,
            started_at=now,
        )
        db.add(row)
        await db.flush()
        turn.steps += 1
    if new and (row is not None or event.status == "running"):  # a step past the cap: announced as it goes
        started = {"toolExecutionId": str(execution_id), "tool": tool, "risk": risk, "args": args}
        add_event(
            db, org_id=turn.org_id, thread_id=turn.thread_id, run_id=turn.run_id, kind="tool_started", data=started
        )
    if event.status == "running" or (row is not None and row.status != "started"):
        return
    result = {"detail": event.detail} if event.status == "succeeded" and event.detail else None
    error = (event.detail or "It failed.") if event.status == "failed" else None
    if row is not None:
        row.status, row.result, row.error, row.finished_at = event.status, result, error, utcnow()
    finished = {
        "toolExecutionId": str(execution_id),
        "tool": tool,
        "status": event.status,
        "result": result,
        "error": error,
    }
    add_event(db, org_id=turn.org_id, thread_id=turn.thread_id, run_id=turn.run_id, kind="tool_finished", data=finished)


async def ask_permission(
    db: AsyncSession, desktop_id: uuid.UUID, turn_id: uuid.UUID, ask: PermissionAsk, settings: Settings
) -> PermissionAnswer:
    """The agent asks before an action: BotDesk's policy decides at the run's level now. Allowed or denied
    at once, or an approval the requester answers (`pending` until then; the app asks again). Asking the
    same question again (its `requestId`) reads the answer so far."""
    turn, run = await _desktops_turn(db, desktop_id, turn_id)
    if turn.state != "working":
        raise Conflict(NOT_WORKING)
    tool_call_id = _call_id(QUESTION, ask.request_id)
    recorded = await tool_execution_service.find(db, run.id, tool_call_id)
    if recorded is None:
        now = await run_service.bot_now(db, run.id)
        level = now.security_level if now else "read-only"
        risk, egress = KIND_RISK[ask.kind]
        # Local reads only make addresses ask, never the agent's edits: those stay on the computer.
        tainted = run.tainted or (egress == "open" and turn.has_read)
        decided = policy.decide(level, risk, tainted=tainted, egress=egress)
        trace = decided.trace if tainted == run.tainted else f"{decided.trace} · {policy.READ_TRACE}"
        call = tool_execution_service.NewCall(
            tool_call_id=tool_call_id,
            tool_name=_tool_name(turn.agent, ask.tool),
            args=ask.input,
            risk=decided.risk,
            decision=decided.decision,
            trace=trace,
            error=f"Not allowed at {policy.LEVEL_NAMES[level]}." if decided.decision == "deny" else None,
        )
        draft = tool_execution_service.ApprovalDraft(
            title=ask.title,
            summary=ask.summary,
            tainted=run.tainted,
            expires_at=utcnow() + timedelta(hours=settings.approval_expiry_hours),
            local_turn_id=turn.id,
        )
        ref = tool_execution_service.RunRef(
            run_id=run.id, org_id=run.org_id, thread_id=run.thread_id, bot_id=run.bot_id
        )
        recorded = await tool_execution_service.record_call(db, ref, call, draft if decided.decision == "ask" else None)
        if recorded.approval is not None:
            view = await approval_service.view_by_id(db, recorded.approval.id)
            data = {"approval": approval_service.local_approval_json(view)}
            add_event(
                db, org_id=run.org_id, thread_id=run.thread_id, run_id=run.id, kind="approval_requested", data=data
            )
    answer = await _answer(db, recorded)
    if answer.decision == "allow" and ask.kind == "fetch" and not run.tainted:
        await tool_execution_service.mark_run_tainted(db, run.id)  # it reads outside content from now on
    if answer.decision == "allow" and ask.kind in READS_THE_COMPUTER:
        turn.has_read = True
    return answer


async def withdraw_permission(db: AsyncSession, desktop_id: uuid.UUID, turn_id: uuid.UUID, request_id: str) -> None:
    """The agent stopped waiting for its question (it cancelled it, or moved on): if a person still has to
    answer it, it expires now, so nobody approves an action that will never run. A question already
    decided, never asked, or of an ended turn is left as it is; safe to repeat."""
    await _withdraw(db, desktop_id, turn_id, _call_id(QUESTION, request_id))


async def withdraw_call(db: AsyncSession, desktop_id: uuid.UUID, turn_id: uuid.UUID, call_id: str) -> None:
    """The same for a call to one of BotDesk's tools (ADR 0036) still waiting for its approval. One that is
    running or done stays as it is."""
    await _withdraw(db, desktop_id, turn_id, botdesk_call_id(call_id))


async def _withdraw(db: AsyncSession, desktop_id: uuid.UUID, turn_id: uuid.UUID, tool_call_id: str) -> None:
    turn, run = await _desktops_turn(db, desktop_id, turn_id)
    if turn.state not in OPEN_TURN_STATES:
        return
    recorded = await tool_execution_service.find(db, run.id, tool_call_id)
    if recorded is None or recorded.approval is None:
        return
    await _expire_questions(db, turn, [recorded.approval.id])


async def _expire_questions(db: AsyncSession, turn: LocalTurn, approval_ids: list[uuid.UUID]) -> None:
    """Questions nobody answered expire, and people see them end."""
    for approval_id in approval_ids:
        if await approval_service.expire(db, approval_id):
            view = await approval_service.view_by_id(db, approval_id)
            data = {"approval": approval_service.local_approval_json(view)}
            add_event(
                db, org_id=turn.org_id, thread_id=turn.thread_id, run_id=turn.run_id, kind="approval_decided", data=data
            )


async def _answer(db: AsyncSession, recorded: tool_execution_service.Recorded) -> PermissionAnswer:
    approval = recorded.approval
    if approval is None:
        if recorded.execution.status == "denied":
            return PermissionAnswer(decision="deny", message=recorded.execution.error)
        return PermissionAnswer(decision="allow")
    approval = await db.get(Approval, approval.id, populate_existing=True)
    assert approval is not None
    if approval.status == "pending":
        return PermissionAnswer(decision="pending", approval_id=approval.id)
    if approval.status in ("approved", "edited"):
        return PermissionAnswer(decision="allow", approval_id=approval.id)
    if approval.status == "denied":
        decider = await db.scalar(select(User.name).where(User.id == approval.decided_by))
        return PermissionAnswer(decision="deny", approval_id=approval.id, message=f"Denied by {decider or 'a person'}.")
    return PermissionAnswer(decision="deny", approval_id=approval.id, message="Nobody answered in time.")


async def finish(db: AsyncSession, desktop_id: uuid.UUID, turn_id: uuid.UUID, body: TurnFinish) -> Run | None:
    """The agent is done: the turn ends as the app says, with its reply (or error) and the agent session
    to continue next time. When it stopped at the plan's `limit`, the turn waits for the reset instead (ADR
    0040). Its usage is saved (the member's own plan pays: no cost). Ending an ended turn changes nothing.
    Returns the run to resume, if it waits for this."""
    turn, run = await _desktops_turn(db, desktop_id, turn_id)
    if turn.state not in OPEN_TURN_STATES or turn.state == "waiting_limit":  # told twice
        return None
    if turn.state == "queued":
        raise Conflict(NOT_WORKING)
    turn.agent_session_id = body.session_id or turn.agent_session_id
    if body.status == "succeeded" and body.reply.strip():  # none: the words it streamed are the reply
        turn.reply = body.reply
    if body.usage is not None:
        usage_service.record(
            db,
            org_id=turn.org_id,
            bot_id=turn.bot_id,
            run_id=turn.run_id,
            provider="desktop",
            model_id=LocalAgentModel(turn.agent, turn.model).id,
            # Capped to what the usage table's INTEGER columns hold: a number too big to save would
            # fail the whole finish (a 500 the app retries until the turn is lost, reply and all).
            input_tokens=min(body.usage.input_tokens, MAX_TOKENS),
            output_tokens=min(body.usage.output_tokens, MAX_TOKENS),
            cost_usd=0.0,
            estimated=True,
        )
    agent = LOCAL_AGENTS.get(turn.agent, turn.agent)
    error = (body.error or f"{agent} stopped without saying why.") if body.status == "failed" else None
    if body.status == "failed" and body.limit is not None and not run.stop_requested and not await _backup_of(db, turn):
        if not await _can_go_on(db, turn):
            error = f"{(error or '')[:1500]} {NOT_SAFE}"  # the column holds 2000
        elif turn.attempts < MAX_ATTEMPTS:
            await _wait_for_reset(db, turn, body.limit)
            return None
    await _end(db, turn, state=body.status, error=error)
    return run if run.status == "waiting_desktop" else None


async def _wait_for_reset(db: AsyncSession, turn: LocalTurn, limit: TurnLimit) -> None:
    """The member's plan reached its limit: the turn waits until it resets, then goes back in the queue
    (`_limit_reset`)."""
    now = utcnow()
    resets_at = as_utc(limit.resets_at) if limit.resets_at else None
    if resets_at is None or resets_at > now + MAX_RESET:  # unknown, or not believable: try in an hour
        turn.resume_at = now + timedelta(hours=1)
    else:
        turn.resume_at = max(resets_at, now) + timedelta(minutes=1)
    await _stop_the_clock(db, turn, now)
    await _let_go(db, turn, step_error=CUT_OFF)
    turn.state, turn.waiting_reason, turn.waiting_since, turn.detail = "waiting_limit", "limit", now, None
    await _announce(db, turn)


async def _backup_of(db: AsyncSession, turn: LocalTurn) -> str:
    """The bot's backup model now ("" for none)."""
    return await db.scalar(select(Bot.backup_model_id).where(Bot.id == turn.bot_id)) or ""


async def _can_go_on(db: AsyncSession, turn: LocalTurn) -> bool:
    """Whether the turn may be worked on again: by continuing the agent's session, which knows what it did,
    or by starting over when it did nothing but read. Nothing is ever repeated blindly."""
    return turn.agent_session_id is not None or not await _may_have_changed(db, turn)


async def _may_have_changed(db: AsyncSession, turn: LocalTurn) -> bool:
    """Whether the agent did, or was allowed to do, more than read: on the computer, or with BotDesk's tools
    outside BotDesk."""
    if turn.steps >= MAX_STEPS:  # the steps after these weren't kept
        return True
    call_id, risk = ToolExecution.tool_call_id, ToolExecution.risk
    found = await db.scalar(
        select(ToolExecution.id)
        .where(
            ToolExecution.run_id == turn.run_id,
            or_(
                and_(call_id.like(f"{OWN_STEP}:%"), risk != "read"),
                and_(call_id.like(f"{QUESTION}:%"), risk != "read", ToolExecution.status == "ready"),
                and_(
                    call_id.like(f"{BOTDESK_CALL}:%"),
                    risk.not_in(("read", "write-internal")),
                    ToolExecution.started_at.is_not(None),
                ),
            ),
        )
        .limit(1)
    )
    return found is not None


# Another model for a turn that waits (ADR 0040)


async def switch(db: AsyncSession, run: Run, *, model_id: str) -> tuple[LocalTurn, Run | None]:
    """Its requester doesn't want to wait: another local agent of theirs takes the same turn, from the start of
    the chat and told what was already done; or an API model does the rest of the run. Returns the turn, and
    the run to resume (for an API model). The caller has checked the model and who asks, and commits."""
    locked = await _lock_run(db, run.id)
    turn = await db.scalar(
        select(LocalTurn).where(LocalTurn.run_id == run.id).with_for_update().execution_options(populate_existing=True)
    )
    waiting = turn is not None and turn.state in OPEN_TURN_STATES and turn.state != "working"
    if locked is None or turn is None or not waiting or locked.stop_requested:
        raise Conflict(NOT_WAITING)
    local = parse_local_agent_model(model_id)
    if local is None:
        turn.switched_to = model_id
        await _end(db, turn, state="failed", error=SWITCHED)
        return turn, locked if locked.status == "waiting_desktop" else None
    desktop = await _ready_desktop(db, turn.requester_id, local.agent) if turn.requester_id else None
    if desktop is None:
        raise Conflict(f"{local.agent_name} isn't ready on any of your computers. Open the BotDesk app there first.")
    await _let_go(db, turn, step_error=CUT_OFF)
    prompt = turn.full_prompt or turn.prompt
    if done := await already_done(db, turn.run_id):
        prompt = f"{prompt}\n\n{taken_over_text(SWITCHED, done)}"
    turn.prompt, turn.full_prompt, turn.resume_session_id, turn.agent_session_id = prompt, None, None, None
    turn.agent, turn.model, turn.desktop_id = local.agent, local.model, desktop.id
    turn.state, turn.attempts, turn.worked_seconds, turn.detail = "queued", 0, 0, None
    _stop_waiting(turn)
    turn.waiting_since = utcnow()
    await _announce(db, turn, desktop.name)
    await notify_desktop(db, desktop.id)
    return turn, None


# Turns nobody moves on: what the minute's cron does


async def overdue(db: AsyncSession, settings: Settings, now: datetime) -> list[uuid.UUID]:
    """Turns that may be past a limit: queued and not taken in time, working with no call from their desktop for
    a while, taken longer ago than a turn may work and not waiting for anyone now (`_out_of_reach` looks at how
    long they worked), interrupted for long, or waiting for a limit that has reset."""
    waited, gone = now - timedelta(seconds=settings.local_turn_wait_seconds), now - _offline(settings)
    silent = now - timedelta(seconds=settings.local_turn_lost_seconds)
    long_ago = or_(LocalTurn.started_at <= now - _most_work(settings), LocalTurn.worked_seconds > 0)
    since = func.coalesce(LocalTurn.waiting_since, LocalTurn.created_at)
    last_heard = func.coalesce(LocalTurn.last_event_at, LocalTurn.started_at)
    asks = exists().where(Approval.local_turn_id == LocalTurn.id, Approval.status == "pending")
    has_handed_off = exists().where(Task.parent_run_id == LocalTurn.run_id, Task.status.in_(OPEN_TASK_STATUSES))
    query = (
        select(LocalTurn.id)
        .outerjoin(Bot, Bot.id == LocalTurn.bot_id)
        .where(
            or_(
                and_(
                    LocalTurn.state == "queued",
                    or_(since <= gone, and_(since <= waited, LocalTurn.waiting_reason.is_(None))),
                ),
                and_(
                    LocalTurn.state == "working",
                    or_(last_heard <= silent, and_(long_ago, ~asks, ~has_handed_off)),
                ),
                and_(LocalTurn.state == "waiting_limit", LocalTurn.resume_at <= now),
                and_(
                    LocalTurn.state == "interrupted",
                    or_(last_heard <= gone, and_(last_heard <= waited, Bot.backup_model_id != "")),
                ),
            )
        )
        .order_by(LocalTurn.created_at)
        .limit(500)
    )
    return list(await db.scalars(query))


async def move_on(db: AsyncSession, turn_id: uuid.UUID, settings: Settings, now: datetime) -> Run | None:
    """Move one overdue turn on (checked again under its run's lock): it waits, goes back in the queue, or
    ends. Returns the run to resume, if it ended and the run waits for this."""
    run_id = await db.scalar(select(LocalTurn.run_id).where(LocalTurn.id == turn_id))
    run = await _lock_run(db, run_id) if run_id else None
    turn = await db.get(LocalTurn, turn_id, with_for_update=True, populate_existing=True)
    if run is None or turn is None or turn.state not in OPEN_TURN_STATES:
        return None
    name = await _desktop_name(db, turn.desktop_id) or "the computer"
    match turn.state:
        case "queued":
            await _not_taken(db, turn, name, settings, now)
        case "waiting_limit":
            await _limit_reset(db, turn, now)
        case "interrupted":
            await _still_away(db, turn, name, settings, now)
        case _:
            await _out_of_reach(db, turn, name, settings, now)
    return run if run.status == "waiting_desktop" and turn.state not in OPEN_TURN_STATES else None


async def _not_taken(db: AsyncSession, turn: LocalTurn, name: str, settings: Settings, now: datetime) -> None:
    """Queued for too long: the backup model's now, or it waits for the computer to come back, up to a day."""
    since = as_utc(turn.waiting_since or turn.created_at)
    wait = timedelta(seconds=settings.local_turn_wait_seconds)
    if since > now - wait:
        return
    if not await _backup_of(db, turn):
        if since > now - _offline(settings):
            if turn.waiting_reason != "offline":
                turn.waiting_reason = "offline"
                await _announce(db, turn)
                if turn.desktop_id is not None:  # it may have asked just now, too late for the five minutes
                    await notify_desktop(db, turn.desktop_id)
            return
        wait = _offline(settings)
    error = f"{name} didn't pick this up in {_duration(int(wait.total_seconds()))}. Is the BotDesk app open?"
    await _end(db, turn, state="expired", error=error)


async def _limit_reset(db: AsyncSession, turn: LocalTurn, now: datetime) -> None:
    """The plan's limit has reset: back in the queue, for its desktop to carry on (`_pick_up_again`)."""
    if turn.resume_at is None or as_utc(turn.resume_at) > now:
        return
    turn.state = "queued"
    _stop_waiting(turn)
    turn.waiting_since = now
    await _announce(db, turn)
    if turn.desktop_id is not None:
        await notify_desktop(db, turn.desktop_id)


async def _out_of_reach(db: AsyncSession, turn: LocalTurn, name: str, settings: Settings, now: datetime) -> None:
    """Working, but its desktop went quiet: it's interrupted, and carries on when the desktop is back. It fails
    when it couldn't carry on safely, was cut off too often, or ran past its time."""
    if _last_heard(turn) > now - timedelta(seconds=settings.local_turn_lost_seconds):
        if await _worked_for(db, turn, now) < _most_work(settings):
            return
        agent = LOCAL_AGENTS.get(turn.agent, turn.agent)
        limit = _duration(settings.local_turn_max_seconds)
        await _end(db, turn, state="failed", error=f"{agent} on {name} ran past its {limit} limit.")
    elif turn.attempts >= MAX_ATTEMPTS:
        await _end(db, turn, state="failed", error=f"Lost contact with {name}, {turn.attempts} times now.")
    elif not await _can_go_on(db, turn):
        await _end(db, turn, state="failed", error=f"Lost contact with {name}. {NOT_SAFE}")
    else:
        await _stop_the_clock(db, turn, _last_heard(turn))
        turn.state, turn.waiting_reason, turn.waiting_since = "interrupted", "lost", _last_heard(turn)
        turn.resume_at = None
        await _announce(db, turn)


async def _still_away(db: AsyncSession, turn: LocalTurn, name: str, settings: Settings, now: datetime) -> None:
    """Interrupted for long: the backup model takes over after a few minutes, unless the agent had already
    changed something (it knows best how to go on). After a day nobody waits any more."""
    quiet = now - _last_heard(turn)
    if quiet < _offline(settings):
        if quiet < timedelta(seconds=settings.local_turn_wait_seconds) or not await _backup_of(db, turn):
            return
        if await _may_have_changed(db, turn):
            return
    await _end(db, turn, state="failed", error=f"Lost contact with {name}.")


def _offline(settings: Settings) -> timedelta:
    return timedelta(hours=settings.local_turn_offline_hours)


def _most_work(settings: Settings) -> timedelta:
    """The longest a turn may work, with a margin for the app to stop it itself first."""
    return timedelta(seconds=settings.local_turn_max_seconds + settings.local_turn_lost_seconds)


async def _worked_for(db: AsyncSession, turn: LocalTurn, now: datetime) -> timedelta:
    """How long the agent has worked on the turn: its earlier stretches, and this one without the time it waited
    for a person's answer or for a teammate (ADR 0040). Waits that overlap count once."""
    began = as_utc(turn.started_at or turn.created_at)
    questions = await db.execute(
        select(Approval.created_at, Approval.decided_at).where(Approval.local_turn_id == turn.id)
    )
    tasks = await db.execute(select(Task.created_at, Task.finished_at).where(Task.parent_run_id == turn.run_id))
    waits = [(as_utc(since), as_utc(until) if until else now) for since, until in (*questions.all(), *tasks.all())]
    waited, waited_until = timedelta(), began
    for since, until in sorted(waits):
        if until > waited_until:
            waited += until - max(since, waited_until)
            waited_until = until
    return timedelta(seconds=turn.worked_seconds) + max(now - began - waited, timedelta())


async def _stop_the_clock(db: AsyncSession, turn: LocalTurn, at: datetime) -> None:
    """The agent stopped working `at` this moment, for now: what it worked is kept for the next stretch."""
    turn.worked_seconds = int((await _worked_for(db, turn, at)).total_seconds())


def _duration(seconds: int) -> str:
    if seconds % 60:
        return f"{seconds} seconds"
    if seconds >= 7200 and seconds % 3600 == 0:
        return f"{seconds // 3600} hours"
    minutes = seconds // 60
    return "1 minute" if minutes == 1 else f"{minutes} minutes"


async def desktop_unlinked(db: AsyncSession, desktop: Desktop) -> list[Run]:
    """Before a desktop goes: the turns it worked on fail, and turns it never took are cancelled. Returns the
    runs to resume."""
    open_turns = await db.execute(
        select(LocalTurn.id, LocalTurn.run_id)
        .where(LocalTurn.desktop_id == desktop.id, LocalTurn.state.in_(OPEN_TURN_STATES))
        .order_by(LocalTurn.created_at)
    )
    resume: list[Run] = []
    for turn_id, run_id in open_turns.all():
        run = await _lock_run(db, run_id)
        turn = await db.get(LocalTurn, turn_id, with_for_update=True, populate_existing=True)
        if run is None or turn is None or turn.state not in OPEN_TURN_STATES:
            continue
        if turn.attempts > 0 or turn.state == "working":
            await _end(db, turn, state="failed", error=f"{desktop.name} was unlinked.", desktop_name=desktop.name)
        else:
            await _end(db, turn, state="cancelled", desktop_name=desktop.name)
        if run.status == "waiting_desktop":
            resume.append(run)
    return resume


# Shared


async def _end(
    db: AsyncSession, turn: LocalTurn, *, state: str, error: str | None = None, desktop_name: str | None = None
) -> None:
    """End an open turn (its run is locked), and let people see it ended."""
    turn.state, turn.error, turn.finished_at = state, error, utcnow()
    await _let_go(db, turn, step_error=None if state == "succeeded" else ENDED_STEP)
    await _announce(db, turn, desktop_name)


async def _let_go(db: AsyncSession, turn: LocalTurn, *, step_error: str | None) -> None:
    """The agent's process is gone, with the turn or before it carries on: its questions nobody answered
    expire, its steps still going end (failed with `step_error`, if any), and its calls that never started
    never will."""
    pending = await db.scalars(
        select(Approval.id).where(Approval.local_turn_id == turn.id, Approval.status == "pending")
    )
    await _expire_questions(db, turn, list(pending.all()))
    ended = {"status": "failed", "error": step_error} if step_error else {"status": "succeeded"}
    await db.execute(
        update(ToolExecution)
        .where(
            ToolExecution.run_id == turn.run_id,
            ToolExecution.status == "started",
            ToolExecution.tool_call_id.like(f"{OWN_STEP}:%"),
        )
        .values(**ended, finished_at=utcnow())
    )
    await _settle_calls(db, turn)


async def _settle_calls(db: AsyncSession, turn: LocalTurn) -> None:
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


async def _lock_run(db: AsyncSession, run_id: uuid.UUID) -> Run | None:
    return await db.scalar(
        select(Run).where(Run.id == run_id).with_for_update().execution_options(populate_existing=True)
    )
