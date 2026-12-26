"""A worker that goes when there's nothing to do (ADR 0061, WORKER_SLEEPS). `jobs.waking` is the other half.

It's quiet when no job runs, waits or comes due in the next ten minutes. After five quiet minutes (one, when it only
woke for timed work) it holds back every job it's handed from here on, locks the row of `worker_state`, looks once more,
sets the alarm for the next thing that's due, has itself switched off, and writes "asleep". When a step fails it stays
awake and tries again a minute later: that costs hours, and loses nothing.

Before a new version sleeps for the first time, both ways of waking it must have worked: an API asked Vercel for a
worker (`Waker.wake`), and a test alarm went through Vercel's queue and the web service (`Sleeper.rehearse`). A setting
that is missing in one of the three would otherwise only show once nobody is there to wake it.
"""

import asyncio
import logging
import secrets
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timedelta

import httpx
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import as_utc, utcnow
from src.core.vercel import Vercel, VercelTrouble, missing_to_sleep
from src.jobs.postgres import ProcrastinateQueue
from src.jobs.queue import JobEnv, TaskDef
from src.jobs.waking import ALARM_IS_NOT_BACK, NEVER_ASKED_FOR, THE_ROW, locked_state
from src.models import WorkerState

logger = logging.getLogger(__name__)

LOOK_EVERY = 10.0  # seconds
TRY_AGAIN_AFTER = 60.0  # when a step failed
QUIET_AFTER_A_PERSON = timedelta(minutes=5)  # they may well write again
QUIET_AFTER_TIMED_WORK = timedelta(minutes=1)  # and every task that runs each minute ran at least once
SOON = timedelta(minutes=10)  # what is due by then isn't worth a sleep
# The tasks tried it this long (the slowest runs every ten minutes) and it's still there, like a cloud computer that
# can't be stopped. It's tried again whenever the worker is awake, and doesn't keep it awake.
TRIED_LONG_ENOUGH = timedelta(minutes=12)
WAKE_EARLIER = timedelta(minutes=1)  # than what's due: the worker has to start
FURTHEST_ALARM = timedelta(days=1)  # the server is woken four times a day anyway, and sets a new one then

REHEARSE_EVERY = 600.0  # seconds, until the test alarm came back: Vercel tries to deliver one every minute itself

ENDS_WITHIN = 60.0  # seconds from "asleep" until Vercel ends this process
ASK_EVERY = 2.0
SETTLES_WITHIN = 5.0  # woken before it ended: Vercel may still end it, so nothing starts yet

_WORK = text("""
    SELECT EXISTS (SELECT 1 FROM procrastinate_jobs
                    WHERE status = 'doing'
                       OR (status = 'todo' AND COALESCE(scheduled_at, now()) <= now() + make_interval(secs => :soon)))
""")
_NEXT_JOB = text("SELECT min(scheduled_at) FROM procrastinate_jobs WHERE status = 'todo'")


async def next_due(env: JobEnv, db: AsyncSession, tasks: list[TaskDef], now: datetime) -> datetime | None:
    """When the first of these timed tasks has something to do."""
    moments = [await task.next_due(env, db, now - TRIED_LONG_ENOUGH) for task in tasks if task.next_due is not None]
    return min((as_utc(moment) for moment in moments if moment is not None), default=None)


class Sleeper:
    def __init__(self, env: JobEnv, queue: ProcrastinateQueue, vercel: Vercel) -> None:
        self.env = env
        self.queue = queue
        self.vercel = vercel
        self.version = env.settings.vercel_deployment_id
        self._rehearses_at = float("-inf")
        self._said = ""

    async def arrive(self) -> None:
        """This process is here to work: said before its first job, whoever had it switched on."""
        async with self.env.sessionmaker() as db:
            row = await locked_state(db)
            row.state, row.since, row.alarm_at, row.problem = "awake", utcnow(), None, None
            await db.commit()
        self.queue.stay_a_while()
        self.queue.go_on()

    async def rehearse(self) -> None:
        """Once for each version, an alarm that rings at once. The web service hears it, has the worker switched on, and
        hands its mark back to the API, which writes that down (`WakingQueue.came_back`)."""
        if time.monotonic() < self._rehearses_at:
            return
        self._rehearses_at = time.monotonic() + REHEARSE_EVERY
        async with self.env.sessionmaker() as db:
            row = await locked_state(db)
            if row.rehearsed_by == self.version:
                self._rehearses_at = float("inf")
                return
            if row.rehearsal is None or not row.rehearsal.startswith(f"{self.version}:"):
                row.rehearsal = f"{self.version}:{secrets.token_urlsafe(24)}"
            mark = row.rehearsal
            await db.commit()
        problem = None
        try:
            await self.vercel.set_alarm(utcnow(), mark=mark)
        except (VercelTrouble, OSError) as error:  # OSError: the file with the token for the queue
            self._rehearses_at = time.monotonic() + TRY_AGAIN_AFTER
            problem = f"It couldn't be sent: {error if isinstance(error, VercelTrouble) else type(error).__name__}"
            logger.warning("%s %s", ALARM_IS_NOT_BACK, problem)
        async with self.env.sessionmaker() as db:
            row = await locked_state(db)
            if row.rehearsal == mark:
                row.rehearsal_problem = problem
                await db.commit()

    async def run(self) -> None:
        """Until cancelled: sleep whenever it's quiet for long enough."""
        while True:
            try:
                await self.rehearse()
            except Exception:
                logger.warning("Couldn't rehearse the alarm; it's tried again.", exc_info=True)
            await asyncio.sleep(LOOK_EVERY)
            if self.env.runs.has_background_work or self.queue.quiet_for < QUIET_AFTER_TIMED_WORK:
                continue
            try:
                if await self.fall_asleep():
                    await self.until_it_ends()
            except Exception as error:
                logger.warning("The worker stays awake: %s", error, exc_info=not isinstance(error, VercelTrouble))
                self.queue.go_on()
                await asyncio.sleep(TRY_AGAIN_AFTER)

    async def fall_asleep(self) -> bool:
        """False: there's something to do, or there soon is."""
        self.queue.hold_back()  # what comes in from here on isn't begun, and goes back if this process ends
        asleep = False
        try:
            async with self.env.sessionmaker() as db:
                asleep = await self._fall_asleep(db)
        finally:
            if not asleep:
                self.queue.go_on()
        return asleep

    async def _fall_asleep(self, db: AsyncSession) -> bool:
        row, now = await locked_state(db), utcnow()
        if why := self._why_not_yet(row):
            if why != self._said:
                logger.warning(why)
            self._said = why
            return False
        if row.asked_at is not None:
            quiet = min(now - row.asked_at, self.queue.quiet_for)
            if quiet < QUIET_AFTER_A_PERSON:
                return False
        if await db.scalar(_WORK, {"soon": SOON.total_seconds()}):
            return False
        alarm = await self._alarm(db, now)
        if alarm is not None and alarm + WAKE_EARLIER <= now + SOON:
            return False
        if alarm is not None:
            await self.vercel.set_alarm(alarm)
        try:
            await self.vercel.run_workers(0)
            row.state, row.since, row.asked_at, row.alarm_at = "asleep", now, None, alarm
            await db.commit()
        except BaseException:
            # Vercel may have heard "0" all the same. Also when this process is told to end right now, by a deployment:
            # the "0" would hold for the next version too, and nobody would know that it has no worker.
            await asyncio.shield(self._ask_for_one())
            raise
        logger.info("Nothing to do: the worker sleeps%s.", f" until {alarm:%Y-%m-%d %H:%M} UTC" if alarm else "")
        return True

    def _why_not_yet(self, row: WorkerState) -> str | None:
        if row.rehearsed_by != self.version:
            return ALARM_IS_NOT_BACK
        return NEVER_ASKED_FOR if row.waker_seen_at is None else None

    async def _ask_for_one(self) -> None:
        with suppress(VercelTrouble):
            await self.vercel.run_workers(1)

    async def _alarm(self, db: AsyncSession, now: datetime) -> datetime | None:
        """One minute before the next thing that's due, on a full minute."""
        found = [await next_due(self.env, db, self.queue.registry.periodic, now), await db.scalar(_NEXT_JOB)]
        due = min((as_utc(moment) for moment in found if moment is not None), default=None)
        if due is None:
            return None
        return min(due - WAKE_EARLIER, now + FURTHEST_ALARM).replace(second=0, microsecond=0)

    async def until_it_ends(self) -> None:
        """Vercel ends this process within seconds. If it doesn't, or if somebody woke the worker so quickly that this
        is the one that stays, it goes on working."""
        for _ in range(round(ENDS_WITHIN / ASK_EVERY)):
            await asyncio.sleep(ASK_EVERY)
            async with self.env.sessionmaker() as db:
                state = await db.scalar(select(WorkerState.state).where(WorkerState.id == THE_ROW))
            if state != "asleep":
                await asyncio.sleep(SETTLES_WITHIN)
                break
        else:
            logger.warning("Vercel didn't end the worker, so it goes on.")
            await self._ask_for_one()  # or it might still end it, in the middle of something
        await self.arrive()


@asynccontextmanager
async def sleeping(
    env: JobEnv, queue: ProcrastinateQueue, outbound: httpx.AsyncBaseTransport | None = None
) -> AsyncIterator[None]:
    """Around a worker process's work: where WORKER_SLEEPS is on, it switches itself off when it's quiet."""
    missing = missing_to_sleep(env.settings) if env.settings.worker_sleeps else []
    if missing:
        logger.error("WORKER_SLEEPS is on without %s: the worker stays on.", missing)
    if missing or not env.settings.worker_sleeps:
        yield
        return
    sleeper = Sleeper(env, queue, Vercel(env.settings, outbound))
    await sleeper.arrive()
    looking = asyncio.create_task(sleeper.run(), name="sleeper")
    try:
        yield
    finally:
        looking.cancel()
        await asyncio.gather(looking, return_exceptions=True)
