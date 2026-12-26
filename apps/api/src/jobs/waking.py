"""Waking a worker that's only there for work (ADR 0061, WORKER_SLEEPS). `jobs.sleep` is the other half.

The API saves work, commits it, and only then locks the one row of `worker_state`. The worker, before it sleeps, locks
that row first and looks for work second. So either the worker sees what was saved and stays, or the API finds it asleep
and has it switched on: whichever comes first, nothing is left lying (`tests/platform/test_worker_sleeps_postgres.py`).

What wakes it is a saved job, or a row a timed task goes by that changed (`JobRegistry.task(watches=…)`): the worker set
its alarm before a person made a routine for ten minutes from now.
"""

import asyncio
import logging
import secrets
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from datetime import timedelta
from typing import Any

from sqlalchemy import event, inspect, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import ORMExecuteState, Session, SessionTransaction

from src.core.database import create_engine, create_sessionmaker, utcnow
from src.core.vercel import Vercel, VercelTrouble
from src.jobs.postgres import STALLED_WORKER_SECONDS, ProcrastinateQueue
from src.jobs.queue import Job, JobRegistry
from src.models import WorkerState

logger = logging.getLogger(__name__)

THE_ROW = 1
GONE_AFTER = timedelta(seconds=STALLED_WORKER_SECONDS)  # no sign of life: it's asked for again
TRIES = 2
PATIENCE_SECONDS = 20.0  # to wake it, all in all: the request that saved the work waits for this
CONNECTIONS = 2  # the waker's own: one has the row, and the next one waits for it
NOTICED_EVERY = timedelta(seconds=30)  # "a person was here" is written this often at most
SHOWS_ITSELF_EVERY = 60.0  # seconds: how often an API that never woke the worker tries it on one that's there
NUDGE_AFTER_SECONDS = 10.0  # a page that's open asks again when a job waited this long
STOPPED_AFTER_SECONDS = 120.0  # and after this long bots are paused
REPAIRS_EVERY = 60.0  # seconds: whoever asks after a worker that is missed has it asked for again

ALARM_IS_NOT_BACK = "The worker stays on until a test alarm has come back through Vercel's queue."
NEVER_ASKED_FOR = "The worker stays on until this API has asked Vercel for it once."
# The check after a deploy fails by these words (`.github/workflows/deploy.yml`).
WHAT_TO_DO = 'Check VERCEL_WORKER_TOKEN, or press "Clear scaling overrides" for the worker in Vercel.'

_HEARTBEAT = text(
    "SELECT EXISTS (SELECT 1 FROM procrastinate_workers WHERE last_heartbeat > now() - make_interval(secs => :seconds))"
)
# A job that has been due this long. When one without a time was saved is in the queue's own history.
_WAITING = text("""
    SELECT EXISTS (
        SELECT 1 FROM procrastinate_jobs AS job
         WHERE status IN ('todo', 'doing') AND NOT task_name = ANY(:timed)
           AND COALESCE(scheduled_at, (SELECT min(at) FROM procrastinate_events WHERE job_id = job.id))
               < now() - make_interval(secs => :seconds))
""")


async def locked_state(db: AsyncSession) -> WorkerState:
    """The row, locked until the transaction ends."""
    query = select(WorkerState).where(WorkerState.id == THE_ROW).with_for_update()
    row = await db.scalar(query.execution_options(populate_existing=True))
    if row is not None:
        return row
    await db.execute(insert(WorkerState).values(id=THE_ROW, state="asleep", since=utcnow()).on_conflict_do_nothing())
    return (await db.scalars(query.execution_options(populate_existing=True))).one()


class Waker:
    """Has the worker switched on when it isn't there. `sessionmaker` is its own, with its own connections: a request
    keeps its connection while it waits for the wake, so among those there may be none left. And what it saves itself
    wakes nobody."""

    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession], registry: JobRegistry, vercel: Vercel) -> None:
        self.sessionmaker = sessionmaker
        self.watched = registry.watched
        self.vercel = vercel
        self.couldnt_look = False  # the last time: no connection, or none in time. Nothing could be written down then
        self._showed_at = float("-inf")
        self._going: set[asyncio.Task[bool]] = set()  # asyncio keeps only weak references

    async def wake(self, *, for_a_person: bool = True) -> bool:
        """Called after the commit of what the worker is needed for. Whether it's there or on its way. Never fails: the
        work is saved, and an open page (`WakingQueue.nudge`), the next message or the next alarm asks again."""
        try:
            async with asyncio.timeout(PATIENCE_SECONDS), self.sessionmaker() as db:
                comes = await self._wake(db, for_a_person=for_a_person)
            self.couldnt_look = False
            return comes
        except Exception:
            self.couldnt_look = True
            logger.exception("Couldn't see whether the worker is awake.")
            return False

    async def _wake(self, db: AsyncSession, *, for_a_person: bool) -> bool:
        row, now = await locked_state(db), utcnow()
        if for_a_person and (row.asked_at is None or now - row.asked_at >= NOTICED_EVERY):
            row.asked_at = now
        there = await self._is_there(db, row)
        if not there or self._shows_itself(row):
            row.problem = await self._switch_on()
            if row.problem is None:
                row.waker_seen_at = row.waker_seen_at or now
                if not there:
                    row.state, row.since = "waking", now
        await db.commit()
        return there or row.problem is None

    def _shows_itself(self, row: WorkerState) -> bool:
        """The worker is there, but until somebody has asked Vercel for one with success it never sleeps."""
        if row.waker_seen_at is not None or time.monotonic() - self._showed_at < SHOWS_ITSELF_EVERY:
            return False
        self._showed_at = time.monotonic()
        return True

    async def _is_there(self, db: AsyncSession, row: WorkerState) -> bool:
        if row.state == "asleep":
            return False
        if utcnow() - row.since < GONE_AFTER:
            return True  # it just came, or somebody else just asked for it
        return bool(await db.scalar(_HEARTBEAT, {"seconds": GONE_AFTER.total_seconds()}))

    async def _switch_on(self) -> str | None:
        """What went wrong, if anything did."""
        for attempt in range(1, TRIES + 1):
            try:
                await self.vercel.run_workers(1)
                logger.info("Woke the worker.")
                return None
            except VercelTrouble as error:
                logger.warning("Couldn't wake the worker (try %d of %d): %s", attempt, TRIES, error)
                problem = str(error)
        return problem

    def soon(self) -> None:
        """Wake it now, without waiting for it here: a commit just happened. The answer to the request does wait
        (`gathered`): a container on Vercel may stand still the moment its answers are out."""
        going = asyncio.get_running_loop().create_task(self.wake())
        self._going.add(going)
        going.add_done_callback(self._going.discard)
        if (request := _REQUEST.get()) is not None:
            request.append(going)

    async def close(self) -> None:
        await asyncio.gather(*self._going, return_exceptions=True)

    def is_needed_for(self, session: Session) -> bool:
        """Whether something a timed task goes by is about to be saved."""
        return any(type(row) in self.watched for row in session.new) or any(
            inspect(row).attrs[column].history.has_changes()
            for row in session.dirty
            for column in self.watched.get(type(row), ())
        )


_REQUEST: ContextVar[list[asyncio.Task[bool]] | None] = ContextVar("botdesk_wakes", default=None)


@contextmanager
def gathered() -> Iterator[list[asyncio.Task[bool]]]:
    """Every wake that starts inside the block (in this request)."""
    wakes: list[asyncio.Task[bool]] = []
    before = _REQUEST.set(wakes)
    try:
        yield wakes
    finally:
        _REQUEST.reset(before)


# The sessions of an API whose worker sleeps carry its Waker (`give_sessions`); nobody else's do.

_WAKER = "botdesk.waker"
_WAKES = "botdesk.wakes"  # session.info: the transaction going on saves work


def give_sessions(sessionmaker: async_sessionmaker[AsyncSession], waker: Waker) -> None:
    sessionmaker.configure(info={_WAKER: waker})


@event.listens_for(Session, "before_flush")
def _notice_timed_rows(session: Session, _context: Any, _instances: Any) -> None:
    waker: Waker | None = session.info.get(_WAKER)
    if waker is not None and waker.is_needed_for(session):
        session.info[_WAKES] = True


@event.listens_for(Session, "do_orm_execute")
def _notice_timed_statements(execute: ORMExecuteState) -> None:
    waker: Waker | None = execute.session.info.get(_WAKER)
    if waker is None or not (execute.is_update or execute.is_insert):
        return
    if execute.bind_mapper is not None and execute.bind_mapper.class_ in waker.watched:
        execute.session.info[_WAKES] = True


@event.listens_for(Session, "after_commit")
def _wake_after_commit(session: Session) -> None:
    if session.in_nested_transaction():
        return  # only a savepoint: nothing is saved yet
    if session.info.pop(_WAKES, False):
        session.info[_WAKER].soon()


@event.listens_for(Session, "after_transaction_end")
def _forget_after_rollback(session: Session, transaction: SessionTransaction) -> None:
    if transaction.parent is None:
        session.info.pop(_WAKES, None)


class WakingQueue:
    """The API's job queue where the worker sleeps: the queue itself, and whoever is needed for it."""

    def __init__(self, queue: ProcrastinateQueue, waker: Waker, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        self.queue = queue
        self.waker = waker
        self.sessionmaker = sessionmaker
        self.version = waker.vercel.settings.vercel_deployment_id
        self._timed = [task.name for task in queue.registry.periodic]
        self._nudged_at = float("-inf")
        self._repaired_at = float("-inf")

    async def defer(self, job: Job, *, db: AsyncSession | None = None) -> None:
        await self.queue.defer(job, db=db)
        if db is None:
            await self.waker.wake()
        else:
            db.sync_session.info.setdefault(_WAKER, self.waker)
            db.sync_session.info[_WAKES] = True

    async def abort(self, queueing_lock: str) -> None:
        await self.queue.abort(queueing_lock)

    async def recover(self, jobs: list[Job]) -> None:
        await self.queue.recover(jobs)
        await self.waker.wake()

    async def wait_until_idle(self) -> None:
        await self.queue.wait_until_idle()

    async def workers(self) -> int:
        return await self.queue.workers()

    async def worker_running(self) -> bool:
        """A worker that sleeps is fine. Bots are paused when it couldn't be woken, or when work has waited for two
        minutes and nobody came. Then it's asked for again: without an open page nobody else would. So is one for a
        version that hasn't rehearsed yet, which the check after a deploy finds out."""
        async with self.sessionmaker() as db:
            if await db.scalar(_HEARTBEAT, {"seconds": GONE_AFTER.total_seconds()}):
                return True
            row = await db.get(WorkerState, THE_ROW)
            is_lost = await self._somebody_waits(db, STOPPED_AFTER_SECONDS)
        failed, is_new = self._failed(row), row is None or row.rehearsed_by != self.version
        if (is_lost or failed or is_new) and time.monotonic() - self._repaired_at >= REPAIRS_EVERY:
            self._repaired_at = time.monotonic()
            failed = not await self.waker.wake(for_a_person=False)
        return not (is_lost or failed)

    def _failed(self, row: WorkerState | None) -> bool:
        """The last wake didn't work. Perhaps no job waits for it: it may have been for a routine that's due soon."""
        return self.waker.couldnt_look or (row is not None and row.problem is not None)

    async def came_back(self, mark: str) -> None:
        """The alarm with this mark went through Vercel's queue and the web service, which switched the worker on with
        it. So from now on its version may sleep. Vercel may deliver it twice, and any other mark does nothing."""
        if not mark.startswith(f"{self.version}:"):
            return  # nobody's: the database isn't asked
        async with self.sessionmaker() as db:
            sent = await db.scalar(select(WorkerState.rehearsal).where(WorkerState.id == THE_ROW))
            if sent is None or not secrets.compare_digest(sent.encode(), mark.encode()):
                return  # and a stranger can't have the row locked
            row = await locked_state(db)
            row.rehearsed_by, row.rehearsal, row.rehearsal_problem = self.version, None, None
            await db.commit()
        logger.info("The worker's test alarm came back: it may sleep from now on.")

    async def why_it_stays_on(self) -> str | None:
        """Why the worker may not sleep yet, although this server's does."""
        async with self.sessionmaker() as db:
            row = await db.get(WorkerState, THE_ROW)
        if row is None or row.state == "asleep":
            return None
        if row.rehearsed_by != self.version:
            return " ".join(filter(None, [ALARM_IS_NOT_BACK, row.rehearsal_problem]))
        return NEVER_ASKED_FOR if row.waker_seen_at is None else None

    async def nudge(self) -> None:
        now = time.monotonic()
        if now - self._nudged_at < NUDGE_AFTER_SECONDS:
            return  # another open page just asked
        self._nudged_at = now
        async with self.sessionmaker() as db:
            is_missed = self._failed(await db.get(WorkerState, THE_ROW)) or await self._somebody_waits(
                db, NUDGE_AFTER_SECONDS
            )
        if is_missed:
            await self.waker.wake(for_a_person=False)

    async def _somebody_waits(self, db: AsyncSession, seconds: float) -> bool:
        return bool(await db.scalar(_WAITING, {"timed": self._timed, "seconds": seconds}))


@asynccontextmanager
async def waking(
    queue: ProcrastinateQueue, sessionmaker: async_sessionmaker[AsyncSession], vercel: Vercel
) -> AsyncIterator[WakingQueue]:
    """The API's queue on a server whose worker sleeps; from here on `sessionmaker`'s commits wake it."""
    engine = create_engine(vercel.settings.sqlalchemy_url, connections=CONNECTIONS)
    waker = Waker(create_sessionmaker(engine), queue.registry, vercel)
    give_sessions(sessionmaker, waker)
    try:
        yield WakingQueue(queue, waker, sessionmaker)
    finally:
        await waker.close()
        await engine.dispose()
