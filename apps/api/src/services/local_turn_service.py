"""Local turns (ADR 0033): a run's model step, done by a local agent on its requester's own desktop.

A run whose model is `desktop:<agent>/<model>` hands its step to one of its requester's desktops
(`hand_over`) and waits (`waiting_desktop`). The desktop app takes the turn (`take_next`), streams what the
agent does (`add_events`: words become `message_delta`, steps become tool executions), asks before actions
the bot's security level doesn't allow by itself (`ask_permission`), calls BotDesk's tools
(`local_tool_service`, ADR 0036), and ends it (`finish`). A turn that can't go on for now waits instead of
failing (`local_turn_waits`, ADR 0040). Stopping the run or unlinking the desktop ends it (`run_ended`,
`desktop_unlinked`). Whatever ends a turn hands back the run to resume, when it waits for it; the graph then
reads how the turn ended.

Every change to a turn locks its run's row first, then the turn's, then adds events (the chat's lock), so
a turn can't end twice and a run can't pause while its turn ends unseen. Callers commit, then resume the
runs they're handed and wake the chat (and the desktop, for a new turn).
"""

import hashlib
import json
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from botdesk_plugin_sdk import Egress, RiskClass
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import Settings
from src.core.database import as_utc, utcnow
from src.core.errors import Conflict, NotFound, Unprocessable
from src.models import Approval, ApprovalPicture, Bot, Desktop, LocalTurn, Message, Run, ToolExecution, User
from src.models.desktop import LOCAL_AGENTS, LOCAL_TOOL_PREFIX, OPEN_TURN_STATES, LocalAgentModel
from src.runtime import local_rules, policy
from src.runtime.addresses import GivenAddresses, Source
from src.runtime.limits import GIVEN_ADDRESS_LIMIT
from src.runtime.local_prompt import (
    HISTORY_MESSAGES,
    TurnContext,
    TurnLine,
    carry_on_prompt,
    dated,
    local_turn_prompt,
    turn_instructions,
)
from src.runtime.plans import plan_part
from src.schemas.desktop import (
    LocalTurnOut,
    LocalTurnView,
    ParkedEvent,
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
    resumable_session,
)
from src.services import (
    approval_rule_service,
    approval_service,
    local_turn_record,
    local_turn_waits,
    run_service,
    thread_service,
    tool_execution_service,
    usage_service,
)
from src.services.desktop_service import BotInChat, ready_desktop, runs_browser
from src.services.local_turn_core import (
    BOTDESK_CALL,
    OWN_STEP,
    QUESTION,
    announce,
    desktop_name_of,
    end,
    expire_questions,
    lock_run,
    notify_desktop,
    requester_is_there,
    turn_view,
)
from src.services.local_turn_record import MAX_STEPS
from src.services.push_notices import Tell
from src.services.run_event_service import add_event

REPLY_CHARS = 200_000
LEAST_SECONDS = 60  # what a turn that goes on gets at least, however long it had worked
NOT_FOUND = "This turn isn't for this computer."
NOT_WORKING = "This turn isn't being worked on any more."
NOT_THERE = "You aren't in this chat any more, so its bot can't work for you here."
STEP_TRACE = "A local agent's own step: anything risky it asked about first."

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
    # In the bot's browser on this computer (ADR 0064)
    "site-open": ("read", "open"),
    "site-read": ("read", "fixed"),
    "site-type": ("write-external", "fixed"),
    "site-save": ("write-external", "fixed"),
    "site-final": ("destructive", "fixed"),
    "site-send": ("destructive", "fixed"),
}
# What each of them is called, for rules: `runtime.local_rules`.
SITE_TOOLS: dict[str, str] = {
    **dict.fromkeys(("site-open", "site-read", "site-type"), local_rules.USES_A_SITE),
    "site-save": local_rules.SAVES_FROM_A_SITE,
    "site-final": local_rules.FINAL_ON_A_SITE,
    "site-send": local_rules.SENDS_TO_A_SITE,
}
BROWSES = frozenset(SITE_TOOLS)
LINKS = ("page", "results")  # where a link stands that's followed: on a page, or among a search engine's results
# What puts something of this computer into the agent's hands: a file, a command's output, another tool's
# answer. An address can carry it out, so after one of these a fetch asks (ADR 0042).
READS_THE_COMPUTER = frozenset({"read", "search", "execute", "other"})
# Where the app keeps files that came through BotDesk (ADR 0057) or out of the bot's browser (ADR 0058), in the bot's
# working folder: what's in them is outside text, also for a later turn that opens one.
FROM_OUTSIDE = ("from-botdesk", "from-the-web")
# A question's id stands for one question: its answer isn't an answer to anything else.
ANOTHER_QUESTION = (
    "This isn't what was asked before under the same number, so the answer doesn't count for it. Ask anew."
)
# On the card of a step in the bot's browser that a person overtook (ADR 0064).
PERSON_ACTED = "You did something in the window meanwhile. The bot looks again."
# The bot's browser on the computer it works on was never switched on, or was switched off meanwhile (ADR 0058).
NO_BROWSER = (
    "This bot may not use websites in a browser on this computer. An owner, an admin or whoever made the bot can "
    "switch that on in the bot's settings. Go on without it, or say that you need it."
)
# An app from before ADR 0064 asks before a press, and can't hold what the page does with it. The first one that could
# (0.5.0) had ways round it (`desktop_service.BROWSER_SINCE`).
OLD_BROWSER = (
    "The BotDesk app on this computer is too old for the bot's browser. Ask the person to update it, and go on "
    "without it until then."
)


# What people see of a turn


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
    """Make the run's turn, `queued`, on the requester's desktop that has the agent ready (`ready_desktop` says
    which). One turn per run: asking again returns it. With no such desktop, no turn. `context`: what the run
    knows besides the chat, for the agent's instructions."""
    run = await lock_run(db, run_id)
    if run is None:
        raise NotFound("This run doesn't exist.")
    if existing := await turn_of_run(db, run_id):
        return existing
    bot = await db.get(Bot, run.bot_id)
    assert bot is not None  # a run goes with its bot
    requester = await db.get(User, run.requester_id) if run.requester_id else None
    chat = BotInChat(run.thread_id, run.bot_id)
    desktop = await ready_desktop(db, requester.id, local, chat) if requester else None
    if requester is None or desktop is None:
        who = f"{requester.name} has" if requester else "nobody in particular asked for this run, so there's"
        return NoDesktop(
            f"@{bot.handle} works through {local.agent_name} on the computer of whoever asks, and {who} no linked "
            f"computer with {local.agent_name} ready. Set a backup model in the bot's settings to cover this."
        )
    if not await thread_service.can_follow(db, run.thread_id, requester.id):  # they left while it was queued
        return NoDesktop(f"{requester.name} isn't in this chat any more, so @{bot.handle} can't use their computer.")
    session_id, after, has_read = await _session_to_continue(db, run, desktop.id, local.agent, history)
    several = await run_service.reads_several(db, run.id)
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
        prompt=local_turn_prompt(history, handle=bot.handle, after_message_id=after, answers_several=several),
        full_prompt=local_turn_prompt(history, handle=bot.handle, answers_several=several) if session_id else None,
        resume_session_id=session_id,
        reply_message_id=reply_message_id,
        steps=0,
        has_read=has_read or run.has_read,
        created_at=utcnow(),
    )
    db.add(turn)
    _share_what_was_read(turn, run)
    await db.flush()
    await announce(db, turn, desktop.name)
    await notify_desktop(db, desktop.id)
    return turn


async def _session_to_continue(
    db: AsyncSession, run: Run, desktop_id: uuid.UUID, agent: str, history: Sequence[TurnLine]
) -> tuple[str | None, str | None, bool]:
    """The agent session this chat's previous turn left (same bot, agent and desktop), the message that
    turn answered, so the agent reads only what came after it, and whether the session has read something
    on the computer (it still knows it). Only while that message is still in what the run reads: after
    /new, or long after, the agent starts a fresh session."""
    row = (
        await db.execute(
            select(LocalTurn.agent_session_id, Run.trigger_message_id)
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
    return row.agent_session_id, trigger, await _any_turn_has_read(db, run, desktop_id, agent)


async def _any_turn_has_read(db: AsyncSession, run: Run, desktop_id: uuid.UUID, agent: str) -> bool:
    """Whether any of this chat's turns with this bot, agent and desktop read something on the computer: what a
    stopped or failed one read is still in the session. One that was cut off counts as having read: its last
    steps may never have reached us."""
    found = await db.scalar(
        select(LocalTurn.id)
        .where(
            LocalTurn.thread_id == run.thread_id,
            LocalTurn.bot_id == run.bot_id,
            LocalTurn.agent == agent,
            LocalTurn.desktop_id == desktop_id,
            or_(
                LocalTurn.has_read.is_(True),
                and_(LocalTurn.started_at.is_not(None), LocalTurn.state.in_(("failed", "cancelled"))),
            ),
        )
        .limit(1)
    )
    return found is not None


@dataclass(frozen=True)
class TurnResult:
    """How a turn ended, as the run reads it when it resumes."""

    state: str
    reply: str
    error: str | None
    tainted: bool  # the run read outside content meanwhile (an allowed fetch, a tool's answer)
    plan: list[dict[str, str]]  # as last shown, for the reply to keep
    switched_to: str | None  # the model its requester chose instead (ADR 0040)
    waited: dict[str, Any] | None  # what it waited for, for the reply to say once


async def result_of(db: AsyncSession, run_id: uuid.UUID) -> TurnResult | None:
    """The run's turn once it has ended; None while it's open (or there is none)."""
    row = (
        await db.execute(
            select(LocalTurn, Run.tainted)
            .join(Run, Run.id == LocalTurn.run_id)
            .where(LocalTurn.run_id == run_id)
            .execution_options(populate_existing=True)
        )
    ).first()
    if row is None or row[0].state in OPEN_TURN_STATES:
        return None
    turn, tainted = row
    reply = (turn.reply or "").strip() or f"{LOCAL_AGENTS.get(turn.agent, turn.agent)} finished without a reply."
    return TurnResult(
        state=turn.state,
        reply=reply,
        error=turn.error,
        tainted=tainted,
        plan=turn.plan or [],
        switched_to=turn.switched_to,
        waited=await _waited(db, turn),
    )


async def _waited(db: AsyncSession, turn: LocalTurn) -> dict[str, Any] | None:
    """What the turn waited for, as a part of its reply: {"waits": [{"reason", "agent", "agentName",
    "desktopName"}], "seconds", "requesterId"}. Each once, in order; None when it never waited."""
    waited = turn.waited or []
    if not waited:
        return None
    waits: list[dict[str, Any]] = []
    for wait in waited:
        desktop = await desktop_name_of(db, uuid.UUID(wait["desktopId"])) if wait.get("desktopId") else None
        name = LOCAL_AGENTS.get(wait["agent"], wait["agent"])
        said = {"reason": wait["reason"], "agent": wait["agent"], "agentName": name, "desktopName": desktop}
        if said not in waits:
            waits.append(said)
    return {
        "type": "waited",
        "waits": waits,
        "seconds": sum(int(wait["seconds"]) for wait in waited),
        "requesterId": str(turn.requester_id) if turn.requester_id else None,
    }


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
        await end(db, turn, state="cancelled")


# The desktop's side


async def turn_out(db: AsyncSession, turn: LocalTurn, settings: Settings) -> LocalTurnOut:
    """The turn as its desktop gets it. One that goes on in its agent's own session gets BotDesk's record of what
    that session may not know, instead of the chat it has already read (ADR 0040)."""
    bot = await db.get(Bot, turn.bot_id) if turn.bot_id else None
    now = await run_service.bot_now(db, turn.run_id)
    continues = turn.attempts > 1 and turn.agent_session_id is not None
    left = max(settings.local_turn_max_seconds - turn.worked_seconds, LEAST_SECONDS)
    return LocalTurnOut(
        id=turn.id,
        run_id=turn.run_id,
        org_id=turn.org_id,
        thread_id=turn.thread_id,
        bot=TurnBotOut(id=turn.bot_id, name=bot.name if bot else "A bot", handle=bot.handle if bot else "bot"),
        agent=turn.agent,
        model=turn.model,
        instructions=dated(turn.instructions, utcnow(), await run_service.time_zone_of(db, turn.run_id)),
        prompt=carry_on_prompt(await local_turn_record.record_of_calls(db, turn)) if continues else turn.prompt,
        resume_session_id=turn.agent_session_id if continues else turn.resume_session_id,
        continues=continues,
        security_level=now.security_level if now else "read-only",
        max_seconds=min(left, settings.local_turn_max_seconds),
        created_at=turn.created_at,
    )


async def thread_of_turn(db: AsyncSession, turn_id: uuid.UUID) -> uuid.UUID | None:
    return await db.scalar(select(LocalTurn.thread_id).where(LocalTurn.id == turn_id))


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
    run = await lock_run(db, found)
    turn = await db.scalar(
        select(LocalTurn).where(LocalTurn.id == turn_id).with_for_update().execution_options(populate_existing=True)
    )
    if run is None or turn is None:
        raise NotFound(NOT_FOUND)
    _share_what_was_read(turn, run)
    return turn, run


def _share_what_was_read(turn: LocalTurn, run: Run) -> None:
    """The turn and its run know the same (ADR 0042): what the agent read goes wherever the run's work goes (the
    backup model, bots its reply mentions, teammates), and what a teammate read came back into the session."""
    if turn.has_read != run.has_read:
        turn.has_read = run.has_read = True


async def working_turn(db: AsyncSession, desktop_id: uuid.UUID, turn_id: uuid.UUID) -> tuple[LocalTurn, Run]:
    """This desktop's turn while it may use BotDesk's tools, and its run, both locked until the caller
    commits: nothing ends the turn meanwhile. Not once it ended or its run was stopped, nor for someone
    who left the chat or the organization: their computer keeps its token, not the bot's accounts."""
    turn, run = await _desktops_turn(db, desktop_id, turn_id)
    await _take_up_again(db, turn)
    if turn.state != "working" or _is_stopped(run):
        raise Conflict(NOT_WORKING)
    if not await requester_is_there(db, turn):
        raise Conflict(NOT_THERE)
    return turn, run


def _is_stopped(run: Run) -> bool:
    """Nobody waits for the run's turn any more, or won't in a moment."""
    return run.stop_requested or run.status not in ("running", "waiting_desktop")


async def _take_up_again(db: AsyncSession, turn: LocalTurn) -> None:
    """A call about a turn we had lost contact with: its agent still works on it (ADR 0040)."""
    if local_turn_waits.back(turn, utcnow()):
        await announce(db, turn)


@dataclass(frozen=True)
class Heard:
    """What an events call leaves to do."""

    stop: bool = False  # the app must stop the agent
    parked: bool = False  # the agent ended because it only waited: what it waits for may be there already


async def add_events(db: AsyncSession, desktop_id: uuid.UUID, turn_id: uuid.UUID, events: Sequence[TurnEvent]) -> Heard:
    """What the agent did since the last call (none: a heartbeat). `stop` when the run was stopped (told once;
    after that the turn isn't working, 409)."""
    turn, run = await _desktops_turn(db, desktop_id, turn_id)
    now = utcnow()
    if turn.state == "cancelled" and _not_told_yet(turn):
        turn.last_event_at = now  # told: from now on, 409
        return Heard(stop=True)
    await _take_up_again(db, turn)
    if turn.state != "working":
        raise Conflict(NOT_WORKING)
    if _is_stopped(run):
        await end(db, turn, state="cancelled")
        turn.last_event_at = utcnow()
        return Heard(stop=True)
    if not turn.can_resume and any(isinstance(event, SessionEvent) for event in events):
        # An app that doesn't say which turns it has never gets one back: refused, it ends its turn when it closes.
        raise Unprocessable("This app can't go on with a turn it had, so it keeps no session here.")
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
            _share_what_was_read(turn, run)
        elif isinstance(event, StatusEvent):
            turn.detail = event.text[:200]
            await announce(db, turn)
        elif isinstance(event, PlanEvent):
            _show_plan(db, turn, event)
        elif isinstance(event, SessionEvent):
            turn.agent_session_id = resumable_session(event.id) or turn.agent_session_id
        elif isinstance(event, ParkedEvent) and turn.can_resume and turn.agent_session_id:
            await local_turn_waits.park(db, turn, now)
    _say(db, turn, words)
    return Heard(parked=turn.state == "parked")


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


PLAN_STATUS = {"pending": "pending", "in_progress": "in_progress", "completed": "done"}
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


def _asked_name(agent: str, ask: PermissionAsk) -> str:
    """The tool a question is about. The browser's names go by the kind, which only the app gives: rules hang on
    them, and an agent's own tool could be called anything."""
    if ask.kind in BROWSES:
        return _tool_name(agent, SITE_TOOLS[ask.kind])
    return _tool_name(agent, ask.tool.strip().replace("browser.", "browser_"))


async def _step(db: AsyncSession, turn: LocalTurn, event: StepEvent) -> None:
    """One step of the agent: a tool execution (the first `MAX_STEPS` of the turn), `started` until it
    succeeds or fails, announced as `tool_started` and `tool_finished`."""
    tool = _tool_name(turn.agent, event.tool or event.kind)
    kind = event.kind if event.kind in KIND_RISK else "other"
    risk = KIND_RISK[kind][0]
    if kind in READS_THE_COMPUTER:
        turn.has_read = True
    if _is_from_outside(f"{event.title} {event.detail or ''}"):
        await tool_execution_service.mark_run_tainted(db, turn.run_id)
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


async def why_no_browser(db: AsyncSession, desktop_id: uuid.UUID, bot_id: uuid.UUID, settings: Settings) -> str | None:
    """Why this bot has no browser of its own on this computer (ADR 0058), for its agent; None when it has one: someone
    switched it on for the bot, the server's owner didn't stop it for all, and the app there is new enough. Asked anew
    at every step, so off is off at once."""
    is_on = settings.browser_on_own_computers and await db.scalar(
        select(Bot.browser_on_computer).where(Bot.id == bot_id)
    )
    if not is_on:
        return NO_BROWSER
    app_version = await db.scalar(select(Desktop.app_version).where(Desktop.id == desktop_id))
    return None if runs_browser(app_version or "") else OLD_BROWSER


async def ask_permission(
    db: AsyncSession, desktop_id: uuid.UUID, turn_id: uuid.UUID, ask: PermissionAsk, settings: Settings, *, tell: Tell
) -> PermissionAnswer:
    """The agent asks before an action: BotDesk's policy decides at the run's level now. Allowed or denied
    at once, or an approval the requester answers (`pending` until then; the app asks again). Asking the
    same question again (its `requestId`) reads the answer so far. An agent that goes on after a wait and asks
    what a person answered meanwhile gets that answer (ADR 0040). `tell`: say on their phone
    that it waits."""
    turn, run = await _desktops_turn(db, desktop_id, turn_id)
    await _take_up_again(db, turn)
    if turn.state != "working":
        raise Conflict(NOT_WORKING)
    if not await requester_is_there(db, turn):  # only they may answer, and they can't see it any more
        raise Conflict(NOT_THERE)
    if ask.kind.startswith("browse"):
        return PermissionAnswer(decision="deny", message=OLD_BROWSER)
    if ask.kind in BROWSES and (why := await why_no_browser(db, desktop_id, run.bot_id, settings)):
        return PermissionAnswer(decision="deny", message=why)
    tool_call_id = _call_id(QUESTION, ask.request_id)
    tool = _asked_name(turn.agent, ask)
    # Which kind of step it is belongs to what a person agreed to in the browser: a click there can be final or not.
    args = ask.input | {"step": ask.kind} if ask.kind in BROWSES else ask.input
    may_leave_site = False
    recorded = await local_turn_record.told_before(db, turn, tool_call_id)
    recorded = recorded or await tool_execution_service.find(db, run.id, tool_call_id)
    if recorded is None:
        now = await run_service.bot_now(db, run.id)
        level = now.security_level if now else "read-only"
        risk, egress = KIND_RISK[ask.kind]
        # Local reads only make ask what leaves the computer (an address, a website), never the agent's edits.
        tainted = run.tainted or (turn.has_read and (egress == "open" or ask.kind in BROWSES))
        address: Source | None = None
        if ask.kind == "site-open" and tainted:
            address = await _given_by_a_person(db, run, ask)
        elif ask.kind == "site-read" and ask.input.get("link") in LINKS:
            egress = "open"
            address = "given" if await _links_followed(db, run.id) < GIVEN_ADDRESS_LIMIT else None
        decided = policy.decide(level, risk, tainted=tainted, egress=egress, address=address)
        trace = decided.trace if tainted == run.tainted else f"{decided.trace} · {policy.READ_TRACE}"
        decision = decided.decision
        by_someone = address == "written by a person" or (address == "given" and ask.input["link"] == "results")
        may_leave_site = decision == "auto" and (not tainted or level == "full-access" or by_someone)
        if decision == "ask" and (rule := await _always_allowed(db, turn, run, ask, tool)):
            decision, trace = "auto", f"{trace.rsplit(' → ', 1)[0]} → auto · rule={rule}"
            may_leave_site = not tainted
        call = tool_execution_service.NewCall(
            tool_call_id=tool_call_id,
            tool_name=tool,
            args=args,
            risk=decided.risk,
            decision=decision,
            trace=trace,
            error=f"Not allowed at {policy.LEVEL_NAMES[level]}." if decision == "deny" else None,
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
        asks = decision == "ask"
        same = (call.tool_name, tool_execution_service.args_hash(call.args))
        answered = await local_turn_record.unheard_answer(db, turn, *same) if asks else None
        if answered is not None:
            local_turn_record.tell(turn, tool_call_id, answered)
        recorded = answered or await tool_execution_service.record_call(db, ref, call, draft if asks else None)
        if recorded.created and recorded.approval is not None:
            if ask.picture is not None and ask.kind in BROWSES:
                db.add(ApprovalPicture(approval_id=recorded.approval.id, data=ask.picture))
                await db.flush()
            view = await approval_service.view_by_id(db, recorded.approval.id)
            data = {"approval": approval_service.local_approval_json(view)}
            add_event(
                db, org_id=run.org_id, thread_id=run.thread_id, run_id=run.id, kind="approval_requested", data=data
            )
            await tell(db, "approval", recorded.approval.id, run.org_id)
    elif (recorded.execution.tool_name, recorded.execution.args_hash) != (tool, tool_execution_service.args_hash(args)):
        return PermissionAnswer(decision="deny", message=ANOTHER_QUESTION)
    answer = await _answer(db, turn, recorded, settings)
    if ask.kind in BROWSES and answer.decision == "allow":  # a person who approved it saw this very step
        answer.may_leave_site = may_leave_site or answer.approval_id is not None
    opens_outside = ask.kind == "fetch" or ask.kind in BROWSES or _is_from_outside(json.dumps(ask.input))
    if answer.decision == "allow" and opens_outside and not run.tainted:
        await tool_execution_service.mark_run_tainted(db, run.id)  # it reads outside content from now on
    if answer.decision == "allow" and ask.kind in READS_THE_COMPUTER:
        turn.has_read = run.has_read = True
    return answer


def _is_from_outside(text: str) -> bool:
    return any(folder in text for folder in FROM_OUTSIDE)


async def _links_followed(db: AsyncSession, run_id: uuid.UUID) -> int:
    """How many links the run's bot went after in its browser without anyone asking (ADR 0037, 0058)."""
    followed = await db.scalar(
        select(func.count())
        .select_from(ToolExecution)
        .where(
            ToolExecution.run_id == run_id,
            ToolExecution.tool_name.like(f"local.%.{local_rules.USES_A_SITE}"),
            ToolExecution.decision == "auto",
            ToolExecution.args["link"].as_string().in_(LINKS),
        )
    )
    return followed or 0


async def _always_allowed(
    db: AsyncSession, turn: LocalTurn, run: Run, ask: PermissionAsk, tool: str
) -> uuid.UUID | None:
    """The rule its member saved on this computer, if there is one: for this very command (ADR 0056), which asks
    again after outside text, or for this site or address (ADR 0058, 0064), where all it ever reads is outside text.
    Of several things a page sends at once, each needs one."""
    if turn.desktop_id is None or (ask.kind not in BROWSES and (ask.kind != "execute" or run.tainted)):
        return None
    covered = local_rules.all_covered(tool, ask.input)
    rules = [await approval_rule_service.on_computer(db, run.bot_id, turn.desktop_id, tool, each) for each in covered]
    return rules[0] if rules and all(rules) else None


async def _given_by_a_person(db: AsyncSession, run: Run, ask: PermissionAsk) -> Source | None:
    """Whether a person wrote this very address in the chat (ADR 0037), and nothing goes out with it."""
    address = ask.input.get("address")
    if not isinstance(address, str) or "text" in ask.input:
        return None
    rows = await db.scalars(
        select(Message.parts)
        .where(Message.thread_id == run.thread_id, Message.author_type == "user")
        .order_by(Message.created_at.desc())
        .limit(HISTORY_MESSAGES)
    )
    given = GivenAddresses()
    for parts in rows:
        given.by_a_person(thread_service.text_of(parts))
    return "written by a person" if address in given else None


async def withdraw_permission(
    db: AsyncSession, desktop_id: uuid.UUID, turn_id: uuid.UUID, request_id: str, *, person_acted: bool = False
) -> None:
    """The agent stopped waiting for its question (it cancelled it, or moved on): if a person still has to
    answer it, it expires now, so nobody approves an action that will never run. A question already
    decided, never asked, or of an ended turn is left as it is; safe to repeat. `person_acted`: they did something in
    the bot's browser window meanwhile, and the card says so (ADR 0064)."""
    why = PERSON_ACTED if person_acted else None
    await _withdraw(db, desktop_id, turn_id, _call_id(QUESTION, request_id), why)


async def withdraw_call(db: AsyncSession, desktop_id: uuid.UUID, turn_id: uuid.UUID, call_id: str) -> None:
    """The same for a call to one of BotDesk's tools (ADR 0036) still waiting for its approval. One that is
    running or done stays as it is."""
    await _withdraw(db, desktop_id, turn_id, botdesk_call_id(call_id))


async def _withdraw(
    db: AsyncSession, desktop_id: uuid.UUID, turn_id: uuid.UUID, tool_call_id: str, why: str | None = None
) -> None:
    turn, run = await _desktops_turn(db, desktop_id, turn_id)
    if turn.state not in OPEN_TURN_STATES:
        return
    recorded = await tool_execution_service.find(db, run.id, tool_call_id)
    if recorded is None or recorded.approval is None:
        return
    await expire_questions(db, turn, [recorded.approval.id], why=why)
    if tool_call_id.startswith(f"{QUESTION}:"):
        _agent_knows(recorded.execution)


def _agent_knows(question: ToolExecution) -> None:
    """The agent heard the answer to its question, or doesn't want it: it doesn't count again."""
    question.started_at = question.started_at or utcnow()


async def _answer(
    db: AsyncSession, turn: LocalTurn, recorded: tool_execution_service.Recorded, settings: Settings
) -> PermissionAnswer:
    approval = recorded.approval
    if approval is None:
        if recorded.execution.status == "denied":
            return PermissionAnswer(decision="deny", message=recorded.execution.error)
        return PermissionAnswer(decision="allow")
    approval = await db.get(Approval, approval.id, populate_existing=True)
    assert approval is not None
    if approval.status == "pending":
        park = local_turn_waits.may_park(turn, approval.created_at, settings)
        return PermissionAnswer(decision="pending", approval_id=approval.id, park=park)
    _agent_knows(recorded.execution)
    if approval.status in ("approved", "edited"):
        return PermissionAnswer(decision="allow", approval_id=approval.id)
    if approval.status == "denied":
        decider = await db.scalar(select(User.name).where(User.id == approval.decided_by))
        said = f" They said: {approval.note}" if approval.note else ""
        message = f"Denied by {decider or 'a person'}.{said}"
        return PermissionAnswer(decision="deny", approval_id=approval.id, message=message)
    return PermissionAnswer(decision="deny", approval_id=approval.id, message="Nobody answered in time.")


async def finish(db: AsyncSession, desktop_id: uuid.UUID, turn_id: uuid.UUID, body: TurnFinish) -> Run | None:
    """The agent is done: the turn ends as the app says, with its reply (or error) and the agent session
    to continue next time. Its usage is saved (the member's own plan pays: no cost). Ending an ended turn
    changes nothing. One whose member's plan reached its limit waits instead, unless the bot has a backup model
    (ADR 0040). Returns the run to resume, if it waits for this."""
    turn, run = await _desktops_turn(db, desktop_id, turn_id)
    if turn.state not in OPEN_TURN_STATES:
        return None
    if turn.state not in ("working", "interrupted"):
        raise Conflict(NOT_WORKING)
    await _take_up_again(db, turn)
    if body.status == "succeeded":
        if body.reply.strip():  # none: the words it streamed are the reply
            turn.reply = body.reply
        turn.agent_session_id = body.session_id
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
    # An app that can't go on with a turn it had would get this one never again, or start it from the beginning.
    if body.status == "failed" and body.limit is not None and turn.can_resume and not _is_stopped(run):
        turn.agent_session_id = body.session_id or turn.agent_session_id
        now = await run_service.bot_now(db, run.id)
        if now is not None and not now.backup_model_id:
            error = await local_turn_waits.limit_reached(db, turn, body.limit, utcnow())
            if error is None:
                return None
    await end(db, turn, state=body.status, error=error)
    return run if run.status == "waiting_desktop" else None


async def desktop_unlinked(db: AsyncSession, desktop: Desktop) -> list[Run]:
    """Before a desktop goes: the turns it has worked on fail, and those it never took are cancelled. Returns
    the runs to resume."""
    open_turns = await db.execute(
        select(LocalTurn.id, LocalTurn.run_id)
        .where(LocalTurn.desktop_id == desktop.id, LocalTurn.state.in_(OPEN_TURN_STATES))
        .order_by(LocalTurn.created_at)
    )
    resume: list[Run] = []
    for turn_id, run_id in open_turns.all():
        run = await lock_run(db, run_id)
        turn = await db.get(LocalTurn, turn_id, with_for_update=True, populate_existing=True)
        if run is None or turn is None or turn.state not in OPEN_TURN_STATES:
            continue
        if turn.attempts or turn.state == "working":
            await end(db, turn, state="failed", error=f"{desktop.name} was unlinked.", desktop_name=desktop.name)
        else:
            await end(db, turn, state="cancelled", desktop_name=desktop.name)
        if run.status == "waiting_desktop":
            resume.append(run)
    return resume
