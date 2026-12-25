"""A person undoes what a bot did (ADR 0051): who may, that it happens once, and what the chat is told.

An undo writes in someone's account, so only a member who is in the chat and may decide this action's approval
may ask for it (`approval_service.refuses`), and it goes only through the connection the action used. Nothing
else starts one: no bot, no page, no event that comes twice.

One call moves `undo_state`: empty → started → undone | kept | failed. The move to `started` is a conditional
update, so of two people who click only one does it. A crash leaves it `started`; after `CLAIMED_FOR` anyone who
may can press again, and a tool's `undo` is safe to repeat. Of a run's calls that changed the same thing, the last
goes first (`not_yet`): in another order the way back would be lost. What the chat is told comes in a transaction of its
own (`tell`) that finishes whatever an earlier try left unsaid.

Callers own the transactions: `controllers.undo_controller` commits between these steps, so no connection is
held while an app answers. `runtime.undoing` runs the tool."""

import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, cast

from sqlalchemy import CTE, CursorResult, and_, exists, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from src.core.database import utcnow
from src.core.errors import BadRequest, Forbidden, NotFound
from src.models import Message, Run, Thread, ThreadParticipant, ToolExecution, User
from src.models.run import ACTIVE_STATUSES, PAUSED_STATUSES, really_succeeded
from src.plugins.registry import ToolRegistry
from src.runtime import approval_rules
from src.runtime.checking.receipt import RECEIPT_PART
from src.runtime.checking.record import action_of
from src.services import approval_service, made_files, trust_service, undo_marks
from src.services.run_event_service import add_event, lock_chat
from src.services.run_service import LIMIT_STOP_PART
from src.services.thread_service import FILE_PART, message_out, text_part
from src.services.undo_marks import CANT_GO_ON, SETTLED, SOMEONE, UNDO_LATER_FIRST, Mark, plain_line

CLAIMED_FOR = timedelta(seconds=60)  # longer than one undo may take (`runtime.undoing.SECONDS`)
LINE_CHARS = 300

NOT_FOUND = "This action isn't in a chat you're in."
ONE_CHAT = "Undo what was done in one chat at a time."
STILL_WORKING = "The bot is still working on this. Undo it when it's done."
NO_UNDO = "This can't be undone."
BEING_UNDONE = "Someone is undoing this right now."

GOING = (*ACTIVE_STATUSES, *PAUSED_STATUSES)

# When a call did what it did: of two asked for together, the first can wait for a person.
_ENDED = func.coalesce(ToolExecution.finished_at, ToolExecution.created_at)
_UNSETTLED = or_(ToolExecution.undo_state.is_(None), ToolExecution.undo_state.not_in(SETTLED))


@dataclass(frozen=True)
class Asked:
    """One call somebody wants undone. `answer`: what they're told without trying, if so. `first`: later calls
    of its run that changed the same thing."""

    call: ToolExecution
    run: Run
    answer: tuple[str, str] | None = None
    first: tuple[uuid.UUID, ...] = ()


async def asked_for(
    db: AsyncSession, *, org_id: uuid.UUID, user_id: uuid.UUID, action_ids: Sequence[uuid.UUID], registry: ToolRegistry
) -> list[Asked]:
    """The calls, newest first. Raises unless this member may undo every one of them."""
    ids = set(action_ids)
    rows = (
        await db.execute(
            select(ToolExecution, Run)
            .join(Run, Run.id == ToolExecution.run_id)
            .join(
                ThreadParticipant,
                and_(
                    ThreadParticipant.thread_id == Run.thread_id,
                    ThreadParticipant.participant_type == "user",
                    ThreadParticipant.participant_id == user_id,
                ),
            )
            .where(ToolExecution.id.in_(ids), ToolExecution.org_id == org_id, Run.org_id == org_id)
            .order_by(_ENDED.desc(), ToolExecution.created_at.desc(), ToolExecution.id.desc())
        )
    ).all()
    if len(rows) != len(ids):
        raise NotFound(NOT_FOUND)
    if len({run.thread_id for _, run in rows}) > 1:
        raise BadRequest(ONE_CHAT)
    # Alike ones are decided alike: a hundred labels are one question, not a hundred.
    alike = {(run.id, call.tool_name, call.connection_id, call.decision_trace): call for call, run in rows}
    for call in alike.values():
        if refusal := await approval_service.refuses(db, call, user_id):
            raise Forbidden(refusal)
    run_ids = {run.id for _, run in rows}
    first, going = await _later_at_the_same_place(db, run_ids, registry), await _still_going(db, run_ids)
    return [
        Asked(call, run, _without_trying(call, registry, going=run.id in going), first.get(call.id, ()))
        for call, run in rows
    ]


async def _later_at_the_same_place(
    db: AsyncSession, run_ids: set[uuid.UUID], registry: ToolRegistry
) -> dict[uuid.UUID, tuple[uuid.UUID, ...]]:
    """For each call of these runs, the later ones of the same run and account that changed the same thing and
    can still be undone."""
    call = ToolExecution
    rows = await db.execute(
        select(call.id, call.run_id, call.tool_name, call.connection_id, call.status, call.result, call.undo_state)
        .where(call.run_id.in_(run_ids), call.status == "succeeded", call.risk != "read")
        .order_by(_ENDED.desc(), call.created_at.desc(), call.id.desc())
    )
    later: dict[tuple[uuid.UUID, str, uuid.UUID | None], list[tuple[uuid.UUID, Sequence[undo_marks.Place]]]] = {}
    first: dict[uuid.UUID, tuple[uuid.UUID, ...]] = {}
    for row in rows:  # newest first
        tool = registry.get(row.tool_name)
        if tool is None or not (mine := undo_marks.places(tool, row.result)):
            continue
        same_app = later.setdefault((row.run_id, tool.plugin_id, row.connection_id), [])
        first[row.id] = tuple(other for other, theirs in same_app if undo_marks.touch(mine, theirs))
        if row.undo_state not in SETTLED and really_succeeded(row.status, row.result):
            same_app.append((row.id, mine))
    return first


async def not_yet(db: AsyncSession, one: Asked) -> tuple[str, str] | None:
    """Why this one can't be undone right now, asked when its turn comes: those asked for with it went before.
    It holds the run and those above it, as Continue and Try again do, so of an undo and one of those the second
    hears of the first.
    The caller claims it in the same transaction, and commits either way."""
    chain = Run.id.in_(select(_with_those_above([one.run.id]).c.id))
    # A run before the one that asked for it, as when it ends (`task_service.run_ended`): neither waits for the other.
    held = select(Run.status).where(chain).order_by(Run.created_at.desc(), Run.id.desc()).with_for_update()
    if any(status in GOING for status in await db.scalars(held)):
        return "failed", STILL_WORKING
    if one.first and await db.scalar(select(exists().where(ToolExecution.id.in_(one.first), _UNSETTLED))):
        return "failed", UNDO_LATER_FIRST
    return None


def _without_trying(call: ToolExecution, registry: ToolRegistry, *, going: bool) -> tuple[str, str] | None:
    if not (undo_marks.has_undo(registry.get(call.tool_name)) and really_succeeded(call.status, call.result)):
        return "kept", NO_UNDO
    return ("failed", STILL_WORKING) if going else None


async def _still_going(db: AsyncSession, run_ids: Collection[uuid.UUID]) -> set[uuid.UUID]:
    """Those of these runs that aren't over: they work or wait themselves, or a bot that asked for them does and
    goes on with what they did."""
    up = _with_those_above(run_ids)
    going = select(up.c.asked).join(Run, Run.id == up.c.id).where(Run.status.in_(GOING))
    return set(await db.scalars(going))


def _with_those_above(run_ids: Collection[uuid.UUID]) -> CTE:
    """These runs (`asked`), each with itself and every run that led to it (`id`)."""
    run, above = aliased(Run), aliased(Run)
    up = select(run.id.label("asked"), run.id, run.parent_run_id).where(run.id.in_(run_ids))
    chain = up.cte("runs_above", recursive=True)
    next_up = select(chain.c.asked, above.id, above.parent_run_id).join(chain, above.id == chain.c.parent_run_id)
    return chain.union(next_up)


async def claim(db: AsyncSession, call_id: uuid.UUID, *, user_id: uuid.UUID, now: datetime) -> bool:
    """This member undoes it now. False: somebody has, or is doing it. The caller commits before it starts."""
    free = or_(
        ToolExecution.undo_state.is_(None),
        ToolExecution.undo_state == "failed",
        and_(ToolExecution.undo_state == "started", ToolExecution.undo_at < now - CLAIMED_FOR),
    )
    return await _set(db, call_id, free, undo_state="started", undo_detail=None, undo_by=user_id, undo_at=now)


async def settle(
    db: AsyncSession, call_id: uuid.UUID, *, state: str, detail: str | None, user_id: uuid.UUID, claimed_at: datetime
) -> None:
    """What came of it, unless it took so long that someone else took over."""
    mine = and_(
        ToolExecution.undo_state == "started", ToolExecution.undo_by == user_id, ToolExecution.undo_at == claimed_at
    )
    await _set(db, call_id, mine, undo_state=state, undo_detail=detail, undo_at=utcnow())


async def _set(db: AsyncSession, call_id: uuid.UUID, where: Any, **values: Any) -> bool:
    changed = await db.execute(
        update(ToolExecution)
        .where(ToolExecution.id == call_id, where)
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    return cast(CursorResult[Any], changed).rowcount == 1


# What the chat is told


async def tell(
    db: AsyncSession, *, thread_id: uuid.UUID, action_ids: Sequence[uuid.UUID], registry: ToolRegistry
) -> list[tuple[ToolExecution, str | None]]:
    """After trying: one line in the chat for what was undone, the bot's trust, and the receipts as they are
    now, for everybody who has the chat open. Doing it again says nothing twice. Returns the calls with the
    name of who undid each. The caller commits, then announces the chat."""
    await lock_chat(db, thread_id)
    rows = (
        await db.execute(
            select(ToolExecution, Run, User.name)
            .join(Run, Run.id == ToolExecution.run_id)
            .outerjoin(User, User.id == ToolExecution.undo_by)
            .where(ToolExecution.id.in_(action_ids))
            .order_by(ToolExecution.created_at, ToolExecution.id)
            .execution_options(populate_existing=True)
        )
    ).all()
    unsaid = [row for row in rows if row[0].undo_state == "undone" and row[0].undo_message_id is None]
    for undoer in dict.fromkeys(call.undo_by for call, _, _ in unsaid):
        theirs = [(call, run) for call, run, _ in unsaid if call.undo_by == undoer]
        name = next(name for call, _, name in unsaid if call.undo_by == undoer)
        await _say(db, thread_id, [call for call, _ in theirs], undoer, name or SOMEONE, registry)
        await _take_trust_back(db, theirs, undoer)
    for run in {run.id: run for _, run, _ in rows}.values():
        await _refresh_receipt(db, run, registry)
    await db.flush()
    return [(call, name) for call, _, name in rows]


async def _say(
    db: AsyncSession,
    thread_id: uuid.UUID,
    calls: Sequence[ToolExecution],
    undoer: uuid.UUID | None,
    name: str,
    registry: ToolRegistry,
) -> None:
    """One line, "Ali undid: Draft saved for sara@acme.dev". People see a notice; the bots here read it too
    (`run_service.in_conversation`), so none builds on what's gone. Its `author_id` is who undid it."""
    thread = await db.get(Thread, thread_id)
    assert thread is not None  # a run's chat is removed with it
    message = Message(
        org_id=thread.org_id,
        thread_id=thread.id,
        author_type="system",
        author_id=undoer,
        parts=[text_part(undid(name, calls, registry))],
        status="complete",
        created_at=utcnow(),
    )
    db.add(message)
    await db.flush()
    thread.last_message_at = message.created_at
    for call in calls:
        call.undo_message_id = message.id
    _message_saved(db, message, run_id=None)


def undid(name: str, calls: Sequence[ToolExecution], registry: ToolRegistry) -> str:
    """The line in the chat. What was done can hold words from outside: one line, nothing hidden in it."""
    actions = [action_of(call, registry.get(call.tool_name)) for call in calls]
    labels = list(dict.fromkeys(action.label for action in actions))
    titles = list(dict.fromkeys(action.title for action in actions))
    if len(calls) == 1:
        what = f": {labels[0]}"
    elif len(labels) == 1 or len(titles) == 1:
        what = f" {len(calls)} × {labels[0] if len(labels) == 1 else titles[0]}"  # noqa: RUF001
    else:
        what = f" {len(calls)} actions: {', '.join(titles)}"
    return plain_line(f"{plain_line(name, 80)} undid{what}", LINE_CHARS)


async def _take_trust_back(
    db: AsyncSession, calls: Sequence[tuple[ToolExecution, Run]], undoer: uuid.UUID | None
) -> None:
    """It counts as a no to that kind of action (ADR 0041 §3): once for each kind, however many went together."""
    kinds: dict[tuple[uuid.UUID, str, approval_rules.Kind | None], ToolExecution] = {}
    for call, run in calls:
        kind = approval_rules.kind_of(call.tool_name, call.args, call.connection_id)
        kinds.setdefault((run.bot_id, call.tool_name, kind), call)
    for (bot_id, _, _), call in kinds.items():
        await trust_service.lost_trust(db, bot_id, tool_execution_id=call.id, reason="undone", user_id=undoer)


async def _refresh_receipt(db: AsyncSession, run: Run, registry: ToolRegistry) -> None:
    """The receipt under the run's reply, as it is now, and whether the run can still be continued. Sent out
    again only when it changed."""
    message = await db.get(Message, run.reply_message_id, populate_existing=True) if run.reply_message_id else None
    marks = await _marks(db, run.id, registry)
    if run.receipt is not None:
        run.receipt = undo_marks.refreshed(run.receipt, marks)
    if message is None:  # deleted since (the organization keeps messages for a while only)
        return
    there = {card["fileId"]: card for card in await made_files.cards(db, run)}
    parts = [
        there.get(part["fileId"], part) if part.get("type") == FILE_PART else _as_it_is_now(part, marks)
        for part in message.parts
        if part.get("type") != FILE_PART or part["fileId"] in there  # a file that's gone again needs no card
    ]
    if parts != message.parts:
        message.parts = parts
        _message_saved(db, message, run_id=run.id)


def _as_it_is_now(part: dict[str, Any], marks: dict[str, Mark]) -> dict[str, Any]:
    if part.get("type") == RECEIPT_PART:
        return undo_marks.refreshed(part, marks)
    if part.get("type") == LIMIT_STOP_PART and any(mark.state == "undone" for mark in marks.values()):
        return {**part, "cantContinue": CANT_GO_ON}
    return part


async def _marks(db: AsyncSession, run_id: uuid.UUID, registry: ToolRegistry) -> dict[str, Mark]:
    rows = await db.execute(
        select(ToolExecution, User.name)
        .outerjoin(User, User.id == ToolExecution.undo_by)
        .where(ToolExecution.run_id == run_id, ToolExecution.status == "succeeded", ToolExecution.risk != "read")
    )
    return {str(call.id): mark_of(call, registry, name) for call, name in rows}


def mark_of(call: ToolExecution, registry: ToolRegistry, name: str | None) -> Mark:
    worked = really_succeeded(call.status, call.result)
    return undo_marks.mark(call, registry.get(call.tool_name), worked=worked, by_name=name)


def _message_saved(db: AsyncSession, message: Message, *, run_id: uuid.UUID | None) -> None:
    out = message_out(message).model_dump(mode="json", by_alias=True)
    data = {"message": out}
    add_event(db, org_id=message.org_id, thread_id=message.thread_id, run_id=run_id, kind="message_saved", data=data)
