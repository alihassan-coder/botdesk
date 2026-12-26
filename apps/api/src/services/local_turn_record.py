"""What a local turn's agent did, from BotDesk's own record (ADR 0040: nothing is ever repeated blindly).

Whoever goes on with a turn (its agent in the same session, another one, a backup model) is told what was done.
And because being told isn't a guarantee, the agent that repeats a call it made before it was stopped is
answered from the record the first time (`earlier_call`); an answer a person gave while no agent was there to
hear it counts for the same question asked again (`unheard_answer`)."""

import json
import uuid
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import ColumnElement, and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import as_utc
from src.models import Approval, LocalTurn, Task, ToolExecution
from src.models.desktop import LOCAL_TOOL_PREFIX
from src.models.task import OPEN_TASK_STATUSES
from src.plugins.team import HANDOFF_TOOL
from src.services import tool_execution_service
from src.services.local_turn_core import BOTDESK_CALL, OWN_STEP, QUESTION
from src.services.tool_execution_service import Recorded

MAX_STEPS = 200  # steps kept as tool executions per turn; later ones are only announced
# How much of a call's arguments, and of a teammate's answer, the next one hears; and how many calls.
DONE_ARGS_CHARS = 500
DONE_RESULT_CHARS = 2_000
DONE_LINES = 100
HARMLESS = ("read", "write-internal")  # calls that change nothing outside BotDesk

_ITS_CALLS = ToolExecution.tool_call_id.like(f"{BOTDESK_CALL}:%")
# A question of the agent's own that a person answered (for queries that join its approval). `started_at`: when
# its agent heard the answer.
_UNHEARD_ANSWER = and_(
    ToolExecution.tool_call_id.like(f"{QUESTION}:%"),
    ToolExecution.started_at.is_(None),
    Approval.status != "pending",
)


# Telling whoever goes on


async def already_done(db: AsyncSession, run_id: uuid.UUID) -> list[str]:
    """For whoever takes over from the turn's agent: what it did that mustn't be done twice, oldest first, one
    line each. Its steps on the computer, and its calls to BotDesk's tools with what came of them (a failed one
    may still have been done), those BotDesk is still to make included. Reads are left out."""
    called = and_(_ITS_CALLS, or_(ToolExecution.started_at.is_not(None), ToolExecution.status == "ready"))
    stepped = ToolExecution.tool_call_id.like(f"{OWN_STEP}:%")
    return [_done_line(row) for row in await _calls(db, run_id, ToolExecution.risk != "read", or_(called, stepped))]


async def record_of_calls(db: AsyncSession, turn: LocalTurn) -> list[str]:
    """For the turn's own agent when it goes on: its calls to BotDesk's tools and what came of each, and what
    people decided while it was gone. Its session has its own steps, but not the answers that never reached it."""
    return [_done_line(row) for row in await _calls(db, turn.run_id, or_(_ITS_CALLS, _UNHEARD_ANSWER))]


@dataclass(frozen=True)
class _Row:
    call: ToolExecution
    task: Task | None  # the task it handed over
    approval: Approval | None


async def _calls(db: AsyncSession, run_id: uuid.UUID, *which: ColumnElement[bool]) -> list[_Row]:
    """The run's latest `DONE_LINES` calls of these, oldest first."""
    rows = await db.execute(
        select(ToolExecution, Task, Approval)
        .outerjoin(
            Task, and_(Task.parent_run_id == ToolExecution.run_id, Task.tool_call_id == ToolExecution.tool_call_id)
        )
        .outerjoin(Approval, Approval.tool_execution_id == ToolExecution.id)
        .where(ToolExecution.run_id == run_id, *which)
        .order_by(ToolExecution.created_at.desc(), ToolExecution.id)
        .limit(DONE_LINES)
    )
    return [_Row(*row) for row in reversed(rows.all())]


def _done_line(row: _Row) -> str:
    call = row.call
    if call.tool_call_id.startswith(f"{QUESTION}:"):
        answer = "allowed. Do it if it's still needed" if call.status == "ready" else f"{_no(row)}, so don't do it"
        return f"You asked: {_what(call)}: {answer}"
    if call.tool_name.startswith(LOCAL_TOOL_PREFIX):
        how = {"succeeded": "done", "failed": "it failed, or was cut off"}.get(call.status, "not finished")
        return f"{_what(call)}: {how}"
    return f"{call.tool_name} {_args(call)}: {_came_of(row)}"


def _no(row: _Row) -> str:
    if row.approval is None or row.approval.status != "denied":
        return "not allowed"
    return f"a person said no ({row.approval.note})" if row.approval.note else "a person said no"


def _what(call: ToolExecution) -> str:
    title = call.args.get("title")
    if isinstance(title, str) and title:
        return title
    # As its agent calls the tool: "Bash", not "local.claude-code.Bash".
    name = call.tool_name.split(".", 2)[-1] if call.tool_name.startswith(LOCAL_TOOL_PREFIX) else call.tool_name
    return f"{name} {_args(call)}"


def _args(call: ToolExecution) -> str:
    return json.dumps(call.args, ensure_ascii=False)[:DONE_ARGS_CHARS]


def _came_of(row: _Row) -> str:
    call, task = row.call, row.task
    if task is not None and task.status in OPEN_TASK_STATUSES:
        return "the teammate hasn't finished, and stops when you end your reply"
    if task is not None:
        return f"done, with this answer: {(task.result or '')[:DONE_RESULT_CHARS]}" if task.result else task.status
    match call.status:
        case "succeeded":
            return "done"
        case "denied":
            return f"{_no(row)}, so it wasn't done"
        case "failed":
            return call.error or "it failed"
        case "waiting_approval":
            return "not done yet"
        case "ready":
            return "approved; BotDesk makes it, so don't make it yourself"
        case _:
            return call.error or "unknown: it started, and nobody can tell whether it was done"


# Whether it's safe to go on without the session


async def may_have_changed(db: AsyncSession, turn: LocalTurn) -> bool:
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
                and_(_ITS_CALLS, risk.not_in(HARMLESS), ToolExecution.started_at.is_not(None)),
            ),
        )
        .limit(1)
    )
    return found is not None


# What its agent still waits for


async def pending_question(db: AsyncSession, turn: LocalTurn) -> bool:
    return bool(
        await db.scalar(select(exists().where(Approval.local_turn_id == turn.id, Approval.status == "pending")))
    )


async def open_task(db: AsyncSession, turn: LocalTurn) -> bool:
    waits = exists().where(Task.parent_run_id == turn.run_id, Task.status.in_(OPEN_TASK_STATUSES))
    return bool(await db.scalar(select(waits)))


async def unfinished_calls(db: AsyncSession, turn: LocalTurn) -> list[ToolExecution]:
    """Its calls to BotDesk's tools that are approved and not done yet, or running right now."""
    calls = await db.scalars(
        select(ToolExecution)
        .where(
            ToolExecution.run_id == turn.run_id,
            _ITS_CALLS,
            or_(
                ToolExecution.status == "ready",
                and_(ToolExecution.status == "started", ToolExecution.error.is_(None)),
            ),
        )
        .order_by(ToolExecution.created_at, ToolExecution.id)
        .execution_options(populate_existing=True)
    )
    return list(calls)


async def calls_going_on(db: AsyncSession, states: Collection[str]) -> list[datetime]:
    """Since when each call to BotDesk's tools is being made for a turn in one of these states."""
    calls = await db.scalars(
        select(func.coalesce(ToolExecution.started_at, ToolExecution.created_at))
        .join(LocalTurn, LocalTurn.run_id == ToolExecution.run_id)
        .where(
            LocalTurn.state.in_(states), _ITS_CALLS, ToolExecution.status == "started", ToolExecution.error.is_(None)
        )
    )
    return [as_utc(since) for since in calls]


# An agent that makes the same call, or asks the same question, again


async def earlier_call(db: AsyncSession, turn: LocalTurn, tool_name: str, args_hash: str) -> Recorded | None:
    """The same call from before the agent was last started, when it may have done something: it's answered from
    the record instead of being made again. Once: an agent that asks for it again means it."""
    if turn.taken_at is None:
        return None
    rows = await db.execute(
        select(ToolExecution, Approval)
        .outerjoin(Approval, Approval.tool_execution_id == ToolExecution.id)
        .where(
            ToolExecution.run_id == turn.run_id,
            _ITS_CALLS,
            ToolExecution.tool_name == tool_name,
            # One a person edited ran with their arguments; its agent only knows the ones it gave.
            or_(ToolExecution.args_hash == args_hash, Approval.status == "edited"),
        )
        .order_by(ToolExecution.created_at.desc(), ToolExecution.id)
    )
    for call, approval in rows:
        if call.args_hash != args_hash and tool_execution_service.args_hash(approval.args) != args_hash:
            continue
        if call.risk == "read" or as_utc(call.created_at) >= as_utc(turn.taken_at) or _told(turn, call):
            return None
        maybe_done = call.started_at is not None and call.status != "failed"  # a failed one did nothing
        handed_off = call.tool_name == HANDOFF_TOOL and call.status == "succeeded"
        refused = call.status == "denied" and approval is not None
        return Recorded(call, approval, created=False) if maybe_done or handed_off or refused else None
    return None


async def unheard_answer(db: AsyncSession, turn: LocalTurn, tool_name: str, args_hash: str) -> Recorded | None:
    """A person's answer to the same question, given while no agent was there to hear it. It counts for the
    first time the agent that goes on asks the same thing."""
    row = (
        await db.execute(
            select(ToolExecution, Approval)
            .join(Approval, Approval.tool_execution_id == ToolExecution.id)
            .where(
                ToolExecution.run_id == turn.run_id,
                ToolExecution.tool_name == tool_name,
                ToolExecution.args_hash == args_hash,
                _UNHEARD_ANSWER,
            )
            .order_by(ToolExecution.created_at.desc(), ToolExecution.id)
            .limit(1)
        )
    ).first()
    return Recorded(row[0], row[1], created=False) if row else None


def tell(turn: LocalTurn, tool_call_id: str, recorded: Recorded) -> None:
    """The agent asked for something it had asked for before: from now on `tool_call_id` is that one."""
    turn.reminded = {**(turn.reminded or {}), tool_call_id: str(recorded.execution.id)}


async def told_before(db: AsyncSession, turn: LocalTurn, tool_call_id: str) -> Recorded | None:
    """What `tool_call_id` was answered from, when `tell` said so."""
    found = (turn.reminded or {}).get(tool_call_id)
    if found is None:
        return None
    row = (
        await db.execute(
            select(ToolExecution, Approval)
            .outerjoin(Approval, Approval.tool_execution_id == ToolExecution.id)
            .where(ToolExecution.id == uuid.UUID(found), ToolExecution.run_id == turn.run_id)
        )
    ).first()
    return Recorded(row[0], row[1], created=False) if row else None


def _told(turn: LocalTurn, call: ToolExecution) -> bool:
    return str(call.id) in (turn.reminded or {}).values()
