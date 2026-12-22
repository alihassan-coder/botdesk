"""Try again, for a run that ended without an answer: it failed, or someone stopped it.

The chat shows such a run where its reply would have been (`unanswered_runs`), so nobody comes back to a
question that just went quiet. Try again (`try_again`) answers the same message: a failed run goes on from its last
saved step, so nothing it already did is done twice, and one with no step worth keeping starts afresh.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from src.core.config import Settings
from src.core.database import utcnow
from src.core.errors import Conflict
from src.models import LocalTurn, Run, Task
from src.models.run import FINISHED_STATUSES
from src.services import run_service

# A chat's newest ones: enough for the page of messages it opens with.
UNANSWERED_LIMIT = 20
ALREADY_ANSWERED = "This one was answered, so there's nothing to try again."
MESSAGE_GONE = "The message this answered is gone. Send it again."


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


async def try_again(db: AsyncSession, run: Run, *, settings: Settings) -> Again:
    """Answer the same message again. Pressed twice, it's going already: nothing changes. Only the newest
    message of its chat (409 with code "send_instead" otherwise: the web sends the message again, so the
    answer isn't out of order), and not a handoff's task, which has ended. The caller starts it and commits."""
    # Two people (or tabs) pressing at once: the second waits here, and finds the first one's run.
    await db.refresh(run, with_for_update=True)
    if run.status not in FINISHED_STATUSES:
        return Again(run, start=False)
    if (going := await _tried_again(db, run)) is not None:
        return Again(going, start=False)
    if run.status == "succeeded" or run.reply_message_id is not None:
        raise Conflict(ALREADY_ANSWERED)
    if await db.scalar(select(exists().where(Task.child_run_id == run.id))):
        raise Conflict(run_service.TASK_ENDED)
    if await _chat_moved_on(db, run):
        raise Conflict(run_service.CHAT_MOVED_ON, code="send_instead")
    if await _has_steps_to_keep(db, run):
        return Again(run, start=await run_service.queue_again(db, run, settings=settings))
    if run.trigger_message_id is None:
        raise Conflict(MESSAGE_GONE)
    afresh = _same_work(run, settings)
    db.add(afresh)
    await db.flush()
    return Again(afresh, start=True)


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
    """Something else was asked since. Another bot answering the same message doesn't count."""
    return bool(
        await db.scalar(
            select(
                exists().where(
                    Run.thread_id == run.thread_id,
                    Run.created_at > run.created_at,
                    Run.trigger_message_id.is_distinct_from(run.trigger_message_id),
                )
            )
        )
    )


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
        has_read=run.has_read,
        status="queued",
        max_steps=settings.run_max_steps,
        max_seconds=settings.run_max_seconds,
        created_at=utcnow(),
    )
