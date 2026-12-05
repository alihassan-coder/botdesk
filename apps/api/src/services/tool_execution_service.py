"""The `tool_executions` record: every tool call, before and after it runs (ADR 0004 §2).

`run_id` + `tool_call_id` is the idempotency key. Preparing a call twice finds the first row;
running it twice finds `started` or `succeeded` and doesn't call the tool again. The saved
`tool_call_id` is the provider's id with the run's step (`call_key`): some providers reuse ids
("call_0") from one step to the next, and a later step's call is a new one that must run. Every change
of status is a conditional UPDATE. Callers own the transaction (they commit).
"""

import hashlib
import json
import uuid
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import exists, func, or_, select, true, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import utcnow
from src.models import Approval, Run, ToolExecution
from src.plugins.team import is_team_tool

# What a run reads when it carries on after a person checked a call that may have been done.
CHECKED_DONE = "A person checked: it was done."
CHECKED_NOT_DONE = "A person checked: it wasn't done."


def args_hash(args: dict[str, Any]) -> str:
    """SHA-256 of the arguments in a canonical form, so the same call always hashes the same."""
    canonical = json.dumps(args, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


@dataclass(frozen=True)
class RunRef:
    """The run a tool call belongs to."""

    run_id: uuid.UUID
    org_id: uuid.UUID
    thread_id: uuid.UUID
    bot_id: uuid.UUID


@dataclass(frozen=True)
class NewCall:
    """A prepared call, ready to record. `status` follows from the policy's decision."""

    tool_call_id: str
    tool_name: str
    args: dict[str, Any]
    risk: str
    decision: str  # auto | ask | deny | invalid
    trace: str
    error: str | None = None
    connection_id: uuid.UUID | None = None  # the account it works on (and its approval asks about)


@dataclass(frozen=True)
class ApprovalDraft:
    """What the approval card shows, for calls the policy says to ask about."""

    title: str
    summary: str
    tainted: bool
    expires_at: datetime


@dataclass(frozen=True)
class Recorded:
    execution: ToolExecution
    approval: Approval | None
    created: bool  # False when this call was already recorded (the node ran again)


# Room for the step after the provider's id; a longer id is hashed so the key fits its column (120).
_ID_ROOM = 100


def call_key(provider_id: str, step: int) -> str:
    """The saved `tool_call_id`: the provider's id and the run's step (`Run.steps_used`, counted by
    each model step). The same call met again in its step (a node replayed after a crash) gets the
    same key; a reused id in a later step gets a new one, even with the same arguments."""
    if len(provider_id) > _ID_ROOM:
        provider_id = hashlib.sha256(provider_id.encode()).hexdigest()
    return f"{provider_id}#{step}"


async def _step(db: AsyncSession, run_id: uuid.UUID) -> int:
    return await db.scalar(select(Run.steps_used).where(Run.id == run_id)) or 0


_STATUS_FOR = {"auto": "ready", "ask": "waiting_approval", "deny": "denied", "invalid": "failed"}


async def find(db: AsyncSession, run_id: uuid.UUID, tool_call_id: str) -> Recorded | None:
    row = (
        await db.execute(
            select(ToolExecution, Approval)
            .outerjoin(Approval, Approval.tool_execution_id == ToolExecution.id)
            .where(ToolExecution.run_id == run_id, ToolExecution.tool_call_id == tool_call_id)
        )
    ).first()
    return Recorded(execution=row[0], approval=row[1], created=False) if row else None


async def record_call(db: AsyncSession, run: RunRef, call: NewCall, approval: ApprovalDraft | None) -> Recorded:
    """Save the call (and its approval when the policy asks), or return what's already saved.
    `call.tool_call_id` is the provider's id; the row keeps `call_key` of it."""
    key = call_key(call.tool_call_id, await _step(db, run.run_id))
    if existing := await find(db, run.run_id, key):
        return existing
    now = utcnow()
    execution = ToolExecution(
        id=uuid.uuid4(),
        org_id=run.org_id,
        run_id=run.run_id,
        tool_call_id=key,
        tool_name=call.tool_name,
        status=_STATUS_FOR[call.decision],
        risk=call.risk,
        decision=call.decision,
        decision_trace=call.trace,
        args=call.args,
        args_hash=args_hash(call.args),
        error=call.error,
        connection_id=call.connection_id,
        created_at=now,
        finished_at=now if call.decision in ("deny", "invalid") else None,
    )
    pending = None
    if call.decision == "ask" and approval:
        pending = Approval(
            org_id=run.org_id,
            run_id=run.run_id,
            thread_id=run.thread_id,
            bot_id=run.bot_id,
            tool_execution_id=execution.id,
            tool_name=call.tool_name,
            risk=call.risk,
            title=approval.title,
            summary=approval.summary,
            reason=call.trace,
            tainted=approval.tainted,
            args=call.args,
            status="pending",
            created_at=now,
            expires_at=approval.expires_at,
            connection_id=call.connection_id,
        )
    try:
        async with db.begin_nested():
            db.add(execution)
            await db.flush()  # the approval points at this row, so it goes in first
            if pending:
                db.add(pending)
                await db.flush()
    except IntegrityError:  # recorded a moment ago by another attempt
        if existing := await find(db, run.run_id, key):
            return existing
        raise
    return Recorded(execution=execution, approval=pending, created=True)


async def get(db: AsyncSession, execution_id: uuid.UUID) -> ToolExecution | None:
    return await db.get(ToolExecution, execution_id, populate_existing=True)


async def claim(db: AsyncSession, execution_id: uuid.UUID, *, from_status: str = "ready") -> bool:
    """Mark the call `started` just before the tool runs. Only one caller can win."""
    result = await db.execute(
        update(ToolExecution)
        .where(ToolExecution.id == execution_id, ToolExecution.status == from_status)
        .values(status="started", started_at=utcnow())
        .returning(ToolExecution.id)
    )
    return result.first() is not None


async def finish(
    db: AsyncSession, execution_id: uuid.UUID, *, result: dict[str, Any] | None = None, error: str | None = None
) -> None:
    """`succeeded` with its result, or `failed` with why."""
    await db.execute(
        update(ToolExecution)
        .where(ToolExecution.id == execution_id, ToolExecution.status == "started")
        .values(status="failed" if error else "succeeded", result=result, error=error, finished_at=utcnow())
    )


async def note_unknown_outcome(db: AsyncSession, execution_id: uuid.UUID, *, error: str) -> None:
    """The call failed after it may have done its thing: it stays `started` (never run again
    without a person), with why saved next to it."""
    await db.execute(
        update(ToolExecution)
        .where(ToolExecution.id == execution_id, ToolExecution.status == "started")
        .values(error=error)
    )


async def started_call(db: AsyncSession, run_id: uuid.UUID) -> ToolExecution | None:
    """This run's call left `started` (it may or may not have happened), if any."""
    return await db.scalar(
        select(ToolExecution)
        .where(ToolExecution.run_id == run_id, ToolExecution.status == "started")
        .order_by(ToolExecution.created_at.desc())
        .limit(1)
    )


async def settle_by_a_person(
    db: AsyncSession, execution_id: uuid.UUID, *, run_id: uuid.UUID, done: bool
) -> ToolExecution | None:
    """A person checked whether a call left `started` happened: `succeeded` with a note that says
    so, or `failed` with "it wasn't done" (the model may try again, as a new call). Only while its
    run waits for that answer, and only once: None if someone answered first or the run was
    stopped. The caller commits."""
    waiting = exists().where(Run.id == run_id, Run.status == "needs_attention")
    answer: dict[str, Any] = (
        {"status": "succeeded", "result": {"note": CHECKED_DONE}, "error": None}
        if done
        else {"status": "failed", "result": None, "error": CHECKED_NOT_DONE}
    )
    return await db.scalar(
        update(ToolExecution)
        .where(ToolExecution.id == execution_id, ToolExecution.status == "started", waiting)
        .values(**answer, finished_at=utcnow())
        .returning(ToolExecution)
    )


async def unknown_outcome(db: AsyncSession, run_id: uuid.UUID) -> str | None:
    """Why one of this run's calls may or may not have happened (`note_unknown_outcome`), if any."""
    return await db.scalar(
        select(ToolExecution.error)
        .where(ToolExecution.run_id == run_id, ToolExecution.status == "started", ToolExecution.error.is_not(None))
        .limit(1)
    )


async def mark_run_tainted(db: AsyncSession, run_id: uuid.UUID) -> None:
    """The run has read outside text. From now on, risky calls ask (ADR 0004 §5)."""
    await db.execute(update(Run).where(Run.id == run_id).values(tainted=True))


# How a finished call shows in the reply. Calls in any other state never reach a saved reply.
_SHOWN_STATUSES = ("succeeded", "failed", "denied")


async def reply_cards(
    db: AsyncSession, run_id: uuid.UUID, *, exclude_execution_ids: Collection[str] = ()
) -> list[dict[str, Any]]:
    """The cards a run's reply keeps above its text, in the order the calls were made: each
    call's approval card (if it asked), then its tool line ("Used Send email · done"), the same
    as they showed live. One query.

    Leaves out `exclude_execution_ids` (cards already shown in an earlier message of the run, when
    it paused for handed-off tasks) and core tools like `team.handoff`, whose handoff card is what
    people see (ADR 0014)."""
    rows = await db.execute(
        select(ToolExecution, Approval.id, Approval.status)
        .outerjoin(Approval, Approval.tool_execution_id == ToolExecution.id)
        .where(ToolExecution.run_id == run_id)
        .order_by(ToolExecution.created_at, ToolExecution.id)
    )
    excluded = set(exclude_execution_ids)
    cards: list[dict[str, Any]] = []
    for execution, approval_id, approval_status in rows:
        if str(execution.id) in excluded or is_team_tool(execution.tool_name):
            continue
        if approval_id:
            cards.append({"type": "approval", "approvalId": str(approval_id)})
        if execution.status in _SHOWN_STATUSES and not _denied_by_a_person(execution, approval_status):
            cards.append(tool_call_part(execution))
    return cards


async def execution_ids(db: AsyncSession, run_id: uuid.UUID) -> list[str]:
    """Every tool call this run has recorded so far."""
    return [str(row) for row in await db.scalars(select(ToolExecution.id).where(ToolExecution.run_id == run_id))]


async def settle(
    db: AsyncSession, execution_id: uuid.UUID, *, result: dict[str, Any] | None = None, error: str | None = None
) -> None:
    """A call the graph handled itself (`team.handoff`): straight from `ready` (or `started`) to
    `succeeded` with its result, or `failed` with why."""
    now = utcnow()
    await db.execute(
        update(ToolExecution)
        .where(ToolExecution.id == execution_id, ToolExecution.status.in_(("ready", "started")))
        .values(
            status="failed" if error else "succeeded",
            result=result,
            error=error,
            started_at=func.coalesce(ToolExecution.started_at, now),
            finished_at=now,
        )
    )


async def refuse_approved(db: AsyncSession, execution_id: uuid.UUID, *, error: str, trace: str) -> bool:
    """An approved call (`ready`) that the policy refuses after all (the organization's ceiling
    dropped while it waited): `denied` with why, never run. The approval keeps the person's
    decision. False if the call had moved on already."""
    result = await db.execute(
        update(ToolExecution)
        .where(ToolExecution.id == execution_id, ToolExecution.status == "ready")
        .values(
            status="denied",
            error=error,
            decision_trace=ToolExecution.decision_trace + trace,
            finished_at=utcnow(),
        )
        .returning(ToolExecution.id)
    )
    return result.first() is not None


def _denied_by_a_person(execution: ToolExecution, approval_status: str | None) -> bool:
    """Its approval card already says so (Denied or Expired); a tool line would repeat it. A call
    refused after it was approved keeps its line: the card says Approved."""
    return approval_status in ("denied", "expired") and execution.status == "denied"


# Tools whose saved card keeps what was run and what came back (a command and its output), so
# the chat still shows them after a reload (ADR 0020). Their results are already cut short.
_KEEPS_ARGS_AND_RESULT = ("computer.",)


def tool_call_part(execution: ToolExecution) -> dict[str, Any]:
    """A `tool-call` message part. Same fields as the `tool_finished` event the web shows live;
    a computer tool's also keeps its arguments and its result."""
    part: dict[str, Any] = {
        "type": "tool-call",
        "toolExecutionId": str(execution.id),
        "tool": execution.tool_name,
        "status": execution.status,
    }
    if execution.error and execution.status != "succeeded":
        part["error"] = execution.error
    if execution.tool_name.startswith(_KEEPS_ARGS_AND_RESULT):
        part["args"] = execution.args
        if execution.status == "succeeded" and execution.result is not None:
            part["result"] = execution.result
    return part


async def runs_with_a_started_call(db: AsyncSession, run_ids: list[uuid.UUID]) -> dict[uuid.UUID, str]:
    """Of these runs, the ones with a tool call left `started` (we can't tell if it finished),
    and that tool's name."""
    if not run_ids:
        return {}
    rows = await db.execute(
        select(ToolExecution.run_id, ToolExecution.tool_name).where(
            ToolExecution.run_id.in_(run_ids), ToolExecution.status == "started"
        )
    )
    return {run_id: tool_name for run_id, tool_name in rows}


async def most_used(
    db: AsyncSession, bot_id: uuid.UUID, *, since: datetime, limit: int, exclude_plugins: Collection[str] = ()
) -> list[str]:
    """The tools (full names) a bot called most since `since`, most first, leaving out those of
    `exclude_plugins`: on-demand tools always offers these (ADR 0024). Calls that ran count;
    refused or failed ones don't."""
    count = func.count(ToolExecution.id)
    excluded = [ToolExecution.tool_name.startswith(f"{plugin_id}.") for plugin_id in exclude_plugins]
    rows = await db.execute(
        select(ToolExecution.tool_name, count)
        .join(Run, Run.id == ToolExecution.run_id)
        .where(Run.bot_id == bot_id, ToolExecution.created_at >= since, ToolExecution.status == "succeeded")
        .where(~or_(*excluded) if excluded else true())
        .group_by(ToolExecution.tool_name)
        .order_by(count.desc(), ToolExecution.tool_name)
        .limit(limit)
    )
    return [name for name, _ in rows]
