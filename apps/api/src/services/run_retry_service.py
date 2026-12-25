"""Try again, for a run that ended without an answer: it failed, or someone stopped it.

The chat shows such a run where its reply would have been (`unanswered_runs`), so nobody comes back to a
question that just went quiet. Try again (`try_again`) answers the same message, for the person it works for: a
failed run goes on from its last saved step, so nothing it already did is done twice. One without a saved step (it
was stopped, it worked through a local agent, or the step is gone) would start from nothing, and so do again what it
did: it starts afresh only when it changed nothing outside BotDesk, and otherwise says what it did
(`refuse_to_repeat`), for the person to say what's left.

Once a person undid something it did (ADR 0051), neither Continue nor Try again takes the run up again: its saved
step still says that was done. A new message does ("send_instead"): that run reads in the chat what was undone.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import CTE, Select, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from src.core.config import Settings
from src.core.database import utcnow
from src.core.errors import Conflict
from src.models import LocalTurn, Run, Task, ToolExecution
from src.models.run import FINISHED_STATUSES
from src.plugins.registry import ToolRegistry
from src.services import run_service
from src.services.away_actions import ToolCount, describe
from src.services.undo_marks import CANT_GO_ON

# A chat's newest ones: enough for the page of messages it opens with.
UNANSWERED_LIMIT = 20
ALREADY_ANSWERED = "This one was answered, so there's nothing to try again."
MESSAGE_GONE = "The message this answered is gone. Send it again."
MAYBE_UNDONE = (
    "BotDesk couldn't finish undoing something this bot did, and it may be undone all the same, so the bot can't "
    "just go on. Tell it what to do now."
)
SAY_WHATS_LEFT = "Say in the chat what's left to do."
# A call that was done, and one nobody can tell: it was sent, and no answer was recorded.
DONE, MAYBE_DONE = ("succeeded",), ("started", "unknown")


async def unanswered_runs(db: AsyncSession, thread_id: uuid.UUID) -> list[Run]:
    """A chat's runs that failed or were stopped before their answer was saved, newest first. Left out:
    ones tried again since, tasks of another bot (their handoff card says how they ended), and queued ones
    that never started because a working run read their message, or because someone stopped them."""
    again = aliased(Run)
    query = (
        select(Run)
        .where(
            Run.thread_id == thread_id,
            Run.status.in_(("failed", "cancelled")),
            Run.finished_at.is_not(None),
            Run.reply_message_id.is_(None),
            or_(Run.status == "failed", Run.started_at.is_not(None)),
            ~exists().where(Task.child_run_id == Run.id),
            ~exists().where(
                again.thread_id == Run.thread_id,
                again.bot_id == Run.bot_id,
                again.trigger_message_id == Run.trigger_message_id,
                again.created_at > Run.created_at,
            ),
        )
        .order_by(Run.finished_at.desc(), Run.id.desc())
        .limit(UNANSWERED_LIMIT)
    )
    return list(await db.scalars(query))


@dataclass(frozen=True)
class Again:
    run: Run  # the one answering now: the same run, or a new one
    start: bool  # it was queued just now, so it needs its job


async def try_again(
    db: AsyncSession, run: Run, *, user_id: uuid.UUID, saved_step: bool, registry: ToolRegistry, settings: Settings
) -> Again:
    """Answer the same message again, for the person the run works for (it acts with their rights and their AI
    plan). Pressed twice, it's going already: nothing changes. Only the newest message of its chat (409 with
    code "send_instead" otherwise: the web sends the message again, so the answer isn't out of order), and not a
    handoff's task, which has ended. `saved_step`: its checkpoint is still there (`RunManager.has_saved_step`).
    The caller starts it and commits."""
    run_service.only_its_requester(run, user_id)
    # Two tabs pressing at once: the second waits here, and finds the first one's run.
    await db.refresh(run, with_for_update=True)
    if run.status not in FINISHED_STATUSES:
        return Again(run, start=False)
    if (going := await _tried_again(db, run)) is not None:
        return Again(going, start=False)
    if run.status == "succeeded" or run.reply_message_id is not None:
        raise Conflict(ALREADY_ANSWERED)
    if await db.scalar(select(exists().where(Task.child_run_id == run.id))):
        raise Conflict(run_service.TASK_ENDED)
    moved_on, undone = await _chat_moved_on(db, run), await _undone_since(db, run)
    goes_on = saved_step and not moved_on and not undone and await _has_steps_to_keep(db, run)
    if not goes_on:  # sending the message again would repeat what it did just the same
        await refuse_to_repeat(db, run, registry)
    if moved_on:
        raise Conflict(run_service.CHAT_MOVED_ON, code="send_instead")
    if undone:
        raise Conflict(undone, code="send_instead")
    if goes_on:
        return Again(run, start=await run_service.queue_again(db, run, settings=settings))
    if run.trigger_message_id is None:
        raise Conflict(MESSAGE_GONE)
    afresh = _same_work(run, settings)
    db.add(afresh)
    await db.flush()
    return Again(afresh, start=True)


async def carry_on(
    db: AsyncSession, run: Run, *, user_id: uuid.UUID, saved_step: bool, registry: ToolRegistry, settings: Settings
) -> bool:
    """Continue (`run_service.continue_run`), unless that would do something twice. A message that carries on
    instead ("send_instead") starts a new run, which knows this one's work from its reply: without a whole
    reply (it failed or was stopped, maybe after an earlier Continue) it would do that work again."""
    ended = run.status
    try:
        start = await run_service.continue_run(db, run, user_id=user_id, settings=settings)
        if start and (undone := await _undone_since(db, run)):  # asked while it holds the run, as an undo does
            raise Conflict(undone, code="send_instead")
    except Conflict as refused:
        if refused.code == "send_instead" and ended != "succeeded":
            await refuse_to_repeat(db, run, registry)
        raise
    if start and not saved_step:  # its last step is gone (a restart, on SQLite): it would start from nothing
        await refuse_to_repeat(db, run, registry)
    return start


async def refuse_to_repeat(db: AsyncSession, run: Run, registry: ToolRegistry) -> None:
    """409, naming what was already done, when this run (or a teammate it asked) changed something outside
    BotDesk: starting it from nothing would do that again, unasked."""
    tree = _with_descendants([run.id])
    rows = await db.execute(
        select(ToolExecution.run_id, ToolExecution.tool_name, ToolExecution.risk, ToolExecution.status, func.count())
        .where(
            ToolExecution.run_id.in_(select(tree.c.id)),
            ToolExecution.status.in_((*DONE, *MAYBE_DONE)),
            ToolExecution.undo_state.is_distinct_from("undone"),
        )
        .group_by(ToolExecution.run_id, ToolExecution.tool_name, ToolExecution.risk, ToolExecution.status)
        .order_by(func.min(ToolExecution.created_at), ToolExecution.tool_name)
    )
    own: list[ToolCount] = []
    teammates: list[ToolCount] = []
    maybe: list[ToolCount] = []
    for run_id, tool, risk, status, count in rows:
        used = ToolCount(tool=tool, risk=risk, count=count)
        if not _reaches_outside(used, registry):
            continue
        (maybe if status in MAYBE_DONE else own if run_id == run.id else teammates).append(used)
    said = [
        f"{who} {done}."
        for who, counts in (
            ("It already", own),
            ("A teammate it asked already", teammates),
            ("Check this first, because it may have been done:", maybe),
        )
        if (done := _in_words(counts, registry))
    ]
    if said:
        raise Conflict(" ".join([*said, SAY_WHATS_LEFT]))


async def _undone_since(db: AsyncSession, run: Run) -> str | None:
    """Why this run can't go on, when a person undid something it (or a teammate it asked) did, or is doing so now.
    An undo that failed counts too: the app may have done it, and only its answer got lost."""
    tree = _with_descendants([run.id])
    asked = ToolExecution.undo_state.in_(("started", "undone", "failed"))
    states = select(ToolExecution.undo_state).where(ToolExecution.run_id.in_(select(tree.c.id)), asked).distinct()
    found = set(await db.scalars(states))
    return MAYBE_UNDONE if found == {"failed"} else CANT_GO_ON if found else None


def _reaches_outside(used: ToolCount, registry: ToolRegistry) -> bool:
    """By the risk the tool declares: after a run read outside text, the recorded one says "external-send" for
    a page it only opened."""
    tool = registry.get(used.tool)
    return (tool.spec.risk if tool else used.risk) not in ("read", "write-internal")


def _in_words(counts: list[ToolCount], registry: ToolRegistry) -> str:
    """ "sent an email and archived 3 emails"."""
    lines = [line.text[:1].lower() + line.text[1:] for line in describe(counts, [], registry)]
    return " and ".join([", ".join(lines[:-1]), lines[-1]] if len(lines) > 1 else lines)


async def _tried_again(db: AsyncSession, run: Run) -> Run | None:
    if run.trigger_message_id is None:
        return None
    return await db.scalar(
        select(Run)
        .where(
            Run.thread_id == run.thread_id,
            Run.bot_id == run.bot_id,
            Run.trigger_message_id == run.trigger_message_id,
            Run.created_at > run.created_at,
        )
        .order_by(Run.created_at.desc())
        .limit(1)
    )


async def _chat_moved_on(db: AsyncSession, run: Run) -> bool:
    """Something else was asked since. Another bot answering the same message doesn't count, nor does what this
    message's own runs started: the teammates they handed a task to, or @mentioned."""
    same_message = select(Run.id).where(
        Run.thread_id == run.thread_id, Run.trigger_message_id == run.trigger_message_id
    )
    tree = _with_descendants([run.id] if run.trigger_message_id is None else same_message)
    return bool(
        await db.scalar(
            select(
                exists().where(
                    Run.thread_id == run.thread_id,
                    Run.created_at > run.created_at,
                    Run.id.not_in(select(tree.c.id)),
                )
            )
        )
    )


def _with_descendants(roots: Select[uuid.UUID] | list[uuid.UUID]) -> CTE:
    """These runs, and every run they led to: their tasks' and mentions' runs, those runs' own, and so on."""
    root, below = aliased(Run), aliased(Run)  # their own names: the queries around this one read `runs` too
    tree = select(root.id).where(root.id.in_(roots)).cte("run_tree", recursive=True)
    return tree.union(select(below.id).join(tree, below.parent_run_id == tree.c.id))


async def _has_steps_to_keep(db: AsyncSession, run: Run) -> bool:
    """A failed run goes on from its checkpoint. Not one a person stopped (they start over), nor one that
    worked through a local agent: its local turn has ended, and a run has only one."""
    if run.status != "failed" or not run.steps_used:
        return False
    return not await db.scalar(select(exists().where(LocalTurn.run_id == run.id)))


def _same_work(run: Run, settings: Settings) -> Run:
    return Run(
        org_id=run.org_id,
        bot_id=run.bot_id,
        thread_id=run.thread_id,
        trigger_message_id=run.trigger_message_id,
        parent_run_id=run.parent_run_id,
        hop=run.hop,
        requester_id=run.requester_id,
        security_level=run.security_level,
        # What started it doesn't get cleaner by trying again: a webhook's words, or what it read before.
        tainted=run.tainted,
        has_read=run.has_read,
        follow_up_id=run.follow_up_id,
        status="queued",
        max_steps=settings.run_max_steps,
        max_seconds=settings.run_max_seconds,
        created_at=utcnow(),
    )
