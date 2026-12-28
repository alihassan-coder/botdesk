"""A worker that is switched on only for work (ADR 0061). Most of all: whatever is saved while the worker falls asleep
is still done. Vercel is a fake one; the database, the queue and the row both sides lock are real."""

import asyncio
import logging
import random
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select, text, update

from src.api.v1.routes import health
from src.channels.slack.client import SlackKeys
from src.core.database import create_engine, create_sessionmaker, utcnow
from src.core.errors import Unavailable
from src.core.vercel import Vercel, VercelTrouble
from src.jobs import sleep, waking
from src.jobs.postgres import ProcrastinateQueue
from src.jobs.queue import Job, JobEnv, JobRegistry
from src.jobs.sleep import Sleeper
from src.jobs.tasks import JOBS
from src.jobs.waking import WakingQueue, locked_state
from src.main import create_app
from src.models import Bot, ChannelApp, Lesson, Offer, Routine, Run, User, WorkerState
from src.schemas.health import AlarmIn
from tests.conftest import _client_for, _empty_database, pg_settings, postgres_url
from tests.runs.test_runs_postgres import _bot_chat, _send
from tests.support.slack_fake import APP_KEY, BOT_KEY, FakeSlack
from tests.support.vercel_fake import FakeVercel, it_sleeps

pytestmark = pytest.mark.postgres

ROUNDS = 100  # of each order


@dataclass
class Server:
    """An API and a worker process with nothing in between but the database (and Vercel)."""

    api: WakingQueue
    worker: ProcrastinateQueue
    sleeper: Sleeper
    vercel: FakeVercel
    sessions: Any  # the API's sessionmaker
    ran: list[str]
    due: dict[str, Any]  # what the timed task says it's needed for next

    async def set(self, **values: Any) -> None:
        async with self.sleeper.env.sessionmaker() as db:
            await locked_state(db)
            await db.execute(update(WorkerState).values(**values))
            await db.commit()

    async def row(self) -> WorkerState:
        async with self.sleeper.env.sessionmaker() as db:
            return (await db.scalars(select(WorkerState))).one()

    async def the_worker_is_there(self) -> None:
        """Awake for ten minutes, alive, and nobody wrote lately."""
        self.vercel.asked.clear()
        async with self.sleeper.env.sessionmaker() as db:
            await db.execute(text("DELETE FROM procrastinate_events"))
            await db.execute(text("DELETE FROM procrastinate_jobs"))
            await db.execute(text("DELETE FROM procrastinate_workers"))
            await db.execute(text("INSERT INTO procrastinate_workers DEFAULT VALUES"))
            await db.commit()
        long_ago = utcnow() - timedelta(minutes=10)
        may_sleep = {"waker_seen_at": long_ago, "rehearsed_by": "dpl_test", "rehearsal": None}
        await self.set(state="awake", since=long_ago, asked_at=None, problem=None, **may_sleep)

    async def the_worker_sleeps(self) -> None:
        await self.the_worker_is_there()
        async with self.sleeper.env.sessionmaker() as db:
            await db.execute(text("DELETE FROM procrastinate_workers"))
            await db.commit()
        await self.set(state="asleep")

    async def jobs(self) -> list[str]:
        async with self.sleeper.env.sessionmaker() as db:
            return list(await db.scalars(text("SELECT status::text FROM procrastinate_jobs ORDER BY id")))

    async def until(self, *statuses: str) -> None:
        """Until these are the jobs there are."""
        async with asyncio.timeout(10):
            while await self.jobs() != list(statuses):  # noqa: ASYNC110 - another connection's work
                await asyncio.sleep(0)


@pytest.fixture
async def server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Server]:
    await _empty_database(postgres_url())
    monkeypatch.setattr(sleep, "QUIET_AFTER_A_PERSON", timedelta(0))
    settings = pg_settings(**it_sleeps(tmp_path))
    ran: list[str] = []
    due: dict[str, Any] = {"at": None}
    registry = JobRegistry()

    @registry.task("work")
    async def work(_env: JobEnv, name: str) -> None:
        ran.append(name)

    async def next_due(_env: JobEnv, _db: Any, after: Any) -> Any:
        return due["at"] if due["at"] and due["at"] > after else None

    @registry.task("look", cron="* * * * *", next_due=next_due, watches=(Routine.next_run_at,))
    async def look(_env: JobEnv, timestamp: int) -> None: ...

    vercel = FakeVercel()
    engine = create_engine(settings.sqlalchemy_url)
    sessions, workers_sessions = create_sessionmaker(engine), create_sessionmaker(engine)
    api = ProcrastinateQueue(settings, registry, runs_jobs=False)
    worker = ProcrastinateQueue(settings, registry, shutdown_seconds=0.2)
    await api.open()
    await worker.open()
    env = JobEnv(
        runs=cast(Any, SimpleNamespace(has_background_work=False)),
        queue=worker,
        sessionmaker=workers_sessions,
        settings=settings,
    )
    try:
        async with waking.waking(api, sessions, Vercel(settings, vercel.transport)) as wakes:
            sleeper = Sleeper(env, worker, Vercel(settings, vercel.transport))
            yield Server(wakes, worker, sleeper, vercel, sessions, ran, due)
    finally:
        await api.close()
        await worker.close()
        await engine.dispose()


async def _saved_with_a_change(server: Server) -> None:
    """A job saved the way every request does it: in the transaction that saves the rest."""
    async with server.sessions() as db:
        await server.api.defer(Job("work", {"name": "x"}), db=db)
        await db.commit()
    await server.api.waker.close()  # the answer waits for this


# The race: a job is saved while the worker falls asleep


async def _nothing_is_left_lying(server: Server, slept: bool) -> None:
    """The one thing that must always hold: a job waits, so a worker is there or was asked for last."""
    assert await server.jobs() == ["todo"]
    state = (await server.row()).state
    if slept:
        assert (state, server.vercel.asked) == ("waking", [0, 1])
    else:
        assert (state, server.vercel.asked) == ("awake", [])


async def test_saved_just_before_the_last_look_keeps_it_awake(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    saving: list[asyncio.Task[None]] = []

    async def locks_and_somebody_saves(db: Any) -> WorkerState:
        row = await locked_state(db)
        saving.append(asyncio.create_task(_saved_with_a_change(server)))
        await server.until("todo")
        return row

    monkeypatch.setattr(sleep, "locked_state", locks_and_somebody_saves)
    for _ in range(ROUNDS):
        await server.the_worker_is_there()
        slept = await server.sleeper.fall_asleep()
        await saving.pop()
        assert not slept
        await _nothing_is_left_lying(server, slept)


async def test_saved_between_the_last_look_and_asleep_wakes_it_again(server: Server) -> None:
    saving: list[asyncio.Task[None]] = []

    async def somebody_saves(what: str) -> None:
        if what == "0":  # the worker looked, found nothing, and is being switched off
            saving.append(asyncio.create_task(_saved_with_a_change(server)))
            await server.until("todo")

    server.vercel.before = somebody_saves
    for _ in range(ROUNDS):
        await server.the_worker_is_there()
        slept = await server.sleeper.fall_asleep()
        await saving.pop()
        assert slept
        await _nothing_is_left_lying(server, slept)


async def test_saved_at_any_moment_it_is_never_left_lying(server: Server) -> None:
    chance = random.Random(61)  # noqa: S311 - not a secret
    seen = {True: 0, False: 0}

    async def some_time(_what: str = "") -> None:
        await asyncio.sleep(chance.random() * 0.006)

    async def after(first: float, what: Callable[[], Any]) -> Any:
        await asyncio.sleep(first)
        return await what()

    server.vercel.before = some_time
    for _ in range(2 * ROUNDS):
        await server.the_worker_is_there()
        slept, _ = await asyncio.gather(
            after(chance.random() * 0.02, server.sleeper.fall_asleep),
            after(chance.random() * 0.02, lambda: _saved_with_a_change(server)),
        )
        seen[slept] += 1
        await _nothing_is_left_lying(server, slept)
    assert min(seen.values()) > 0, seen  # or this test looked at one order only


# Waking


async def test_twenty_at_once_wake_it_once(server: Server) -> None:
    await asyncio.gather(*(server.api.defer(Job("work", {"name": str(n)})) for n in range(20)))
    assert server.vercel.asked == [1]
    assert (await server.row()).state == "waking"


async def _a_routine_changes(server: Server) -> None:
    """Only a row: no job waits, and the alarm was set before it."""
    async with server.sessions() as db:
        await db.execute(update(Routine).values(enabled=True))
        await db.commit()
    await server.api.waker.close()


@pytest.mark.parametrize("who", ["the watcher", "an open page"])
async def test_a_wake_that_failed_is_tried_again_though_no_job_waits(server: Server, who: str) -> None:
    """Or a routine for ten minutes from now would run up to six hours late."""
    await server.the_worker_sleeps()
    server.vercel.refuses = {"1"}
    await _a_routine_changes(server)
    assert ((await server.row()).problem, await server.jobs()) == ("Vercel answered 500.", [])

    server.vercel.refuses = set()
    server.vercel.asked.clear()
    if who == "the watcher":
        assert await server.api.worker_running()
    else:
        await server.api.nudge()
    assert server.vercel.asked == [1]
    assert (await server.row()).state == "waking"


async def test_whoever_couldnt_even_look_says_so_and_tries_again(
    server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(waking, "PATIENCE_SECONDS", 0.3)
    await server.the_worker_sleeps()
    async with server.sleeper.env.sessionmaker() as db:
        await locked_state(db)  # somebody else keeps the row, as a database without a free connection would
        await _a_routine_changes(server)
        assert not await server.api.worker_running()
    assert server.vercel.asked == []

    server.api._repaired_at = float("-inf")
    assert await server.api.worker_running()
    assert server.vercel.asked == [1]


async def test_what_is_not_saved_wakes_nobody(server: Server) -> None:
    async with server.sessions() as db:
        await server.api.defer(Job("work", {"name": "x"}), db=db)
        await db.rollback()
        await db.execute(text("SELECT 1"))
        await db.commit()
    async with server.sessions() as db:
        async with db.begin_nested():
            await server.api.defer(Job("work", {"name": "x"}), db=db)
        assert not server.api.waker._going  # only a savepoint: nobody else sees the job yet
        await db.commit()
    await server.api.waker.close()
    assert server.vercel.asked == [1]
    assert await server.jobs() == ["todo"]


async def test_a_change_of_what_a_timed_task_goes_by_wakes_it(server: Server) -> None:
    """Its alarm was set before that. Whatever else changes can wait."""
    async with server.sessions() as db:
        await db.execute(update(User).values(name="Sara Khan"))
        await db.commit()
        assert not server.api.waker._going
        await db.execute(update(Routine).values(enabled=True))
        await db.commit()
    await server.api.waker.close()
    assert server.vercel.asked == [1]


async def test_a_worker_that_died_is_asked_for_again(server: Server) -> None:
    await server.the_worker_is_there()
    await server.api.defer(Job("work", {"name": "x"}))
    assert server.vercel.asked == []
    async with server.sessions() as db:
        await db.execute(text("UPDATE procrastinate_workers SET last_heartbeat = now() - interval '61 seconds'"))
        await db.commit()
    await server.api.defer(Job("work", {"name": "y"}))
    assert server.vercel.asked == [1]


async def test_when_vercel_says_no_bots_are_paused_until_it_says_yes(server: Server) -> None:
    server.vercel.refuses = {"1"}
    await server.api.defer(Job("work", {"name": "x"}))  # it's saved all the same
    assert server.vercel.asked == [1, 1]
    row = await server.row()
    assert (row.state, row.problem) == ("asleep", "Vercel answered 500.")
    assert not await server.api.worker_running()

    server.vercel.refuses = set()
    await server.api.defer(Job("work", {"name": "y"}))
    row = await server.row()
    assert (row.state, row.problem) == ("waking", None)
    assert await server.api.worker_running()


async def test_only_a_call_that_worked_shows_that_it_can_be_woken(server: Server) -> None:
    """The worker is there anyway. Before it may sleep, somebody must have shown that they could switch it on."""
    await server.the_worker_is_there()
    await server.set(waker_seen_at=None)
    server.vercel.refuses = {"1"}
    await server.api.defer(Job("work", {"name": "x"}))
    assert (await server.row()).waker_seen_at is None
    assert await server.api.worker_running()  # it's there, so nobody is told that bots are paused

    server.vercel.refuses = set()
    server.vercel.asked.clear()
    await server.api.defer(Job("work", {"name": "y"}))
    assert server.vercel.asked == []  # not with every message
    server.api.waker._showed_at = float("-inf")
    await server.api.defer(Job("work", {"name": "z"}))
    row = await server.row()
    assert (server.vercel.asked, row.state) == ([1], "awake")
    assert row.waker_seen_at is not None


async def test_an_open_page_asks_again_when_a_job_waits(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    await server.api.queue.defer(Job("work", {"name": "x"}))  # the API died before it could wake anybody
    await server.api.nudge()
    assert server.vercel.asked == []  # it has only just been saved

    async with server.sessions() as db:
        await db.execute(text("UPDATE procrastinate_events SET at = now() - interval '11 seconds'"))
        await db.commit()
    await server.api.nudge()
    assert server.vercel.asked == []  # another page asked a moment ago
    server.api._nudged_at = float("-inf")
    await server.api.nudge()
    assert server.vercel.asked == [1]
    assert (await server.row()).asked_at is None  # nobody wrote: it needn't stay for five minutes


async def test_a_sleeping_worker_is_healthy_and_a_job_nobody_does_is_not(server: Server) -> None:
    await server.the_worker_sleeps()
    assert await _health(server) == {"status": "ok"}
    assert server.vercel.asked == []

    await server.api.defer(Job("work", {"name": "x"}))
    assert await server.api.worker_running()
    async with server.sessions() as db:
        await db.execute(text("UPDATE procrastinate_events SET at = now() - interval '121 seconds'"))
        await db.commit()
    assert not await server.api.worker_running()


async def test_whoever_asks_after_the_worker_has_a_lost_wake_repaired(server: Server) -> None:
    """No page is open, so only the watcher (scripts/watch-server.sh) asks."""
    await server.api.queue.defer(Job("work", {"name": "x"}))  # the API died before it could wake anybody
    async with server.sessions() as db:
        await db.execute(text("UPDATE procrastinate_events SET at = now() - interval '121 seconds'"))
        await db.commit()
    server.vercel.refuses = {"1"}
    assert not await server.api.worker_running()
    tried = len(server.vercel.asked)
    assert tried > 0
    server.vercel.refuses = set()
    assert not await server.api.worker_running()
    assert len(server.vercel.asked) == tried  # once a minute at most, however often it's asked
    server.api._repaired_at = float("-inf")
    await server.api.worker_running()
    assert len(server.vercel.asked) == tried + 1
    assert (await server.row()).state == "waking"


# Falling asleep


async def test_it_sets_an_alarm_for_a_minute_before_what_is_due(server: Server) -> None:
    await server.the_worker_is_there()
    server.due["at"] = due = utcnow() + timedelta(hours=2)
    assert await server.sleeper.fall_asleep()
    expected = (due - timedelta(minutes=1)).replace(second=0, microsecond=0)
    assert [alarm["due"] for alarm in server.vercel.alarms] == [expected.isoformat()]
    row = await server.row()
    assert (row.state, row.alarm_at) == ("asleep", expected)


async def test_a_job_for_later_is_an_alarm_too_and_none_is_further_than_a_day(server: Server) -> None:
    await server.the_worker_is_there()
    await server.api.queue.defer(Job("work", {"name": "x"}, run_at=utcnow() + timedelta(days=3)))
    assert await server.sleeper.fall_asleep()
    alarm = (await server.row()).alarm_at
    assert alarm is not None
    assert timedelta(hours=23, minutes=58) < alarm - utcnow() <= timedelta(days=1)


# The rehearsal: a new version may sleep once an alarm of its own has really rung


def _runs(server: Server) -> Any:
    return SimpleNamespace(queue=server.api, settings=server.sleeper.env.settings)


async def _health(server: Server) -> dict[str, str]:
    return await health.worker_health(_runs(server))


async def test_a_version_deployed_while_the_worker_sleeps_is_woken_to_rehearse(server: Server) -> None:
    """The check after a deploy asks after the worker. Else the old version's zero would stay, and nobody would know
    whether the new one can wake its worker."""
    await server.the_worker_sleeps()
    await server.set(rehearsed_by="dpl_before")
    assert "stays on" in (await _health(server))["staysOn"]
    assert server.vercel.asked == [1]
    assert (await server.row()).state == "waking"
    assert "stays on" in (await _health(server))["staysOn"]
    assert server.vercel.asked == [1]


async def test_a_new_version_that_cant_wake_its_worker_says_what_to_do(server: Server) -> None:
    await server.the_worker_sleeps()
    await server.set(rehearsed_by="dpl_before")
    server.vercel.refuses = {"1"}
    for _ in range(2):  # it isn't asked again right away, and still says so
        with pytest.raises(Unavailable) as stopped:
            await _health(server)
        assert stopped.value.code == "worker_stopped"
        assert waking.WHAT_TO_DO in stopped.value.message
    deploy = Path(__file__).parents[4] / ".github" / "workflows" / "deploy.yml"
    assert "Clear scaling overrides" in waking.WHAT_TO_DO
    assert '*"Clear scaling overrides"*)' in deploy.read_text("utf-8")  # which fails by these words


async def test_a_new_version_sleeps_only_once_its_alarm_came_back(
    server: Server, caplog: pytest.LogCaptureFixture
) -> None:
    await server.the_worker_is_there()
    await server.set(rehearsed_by="dpl_before")
    with caplog.at_level(logging.INFO):
        await server.sleeper.rehearse()
        await server.sleeper.rehearse()  # one is on its way
        assert not await server.sleeper.fall_asleep()
    (alarm,) = server.vercel.alarms
    assert alarm["vqs-delay-seconds"] == "0"
    assert "stays on" in caplog.text
    assert "stays on" in (await _health(server))["staysOn"]
    for shown in (caplog.text, str(await _health(server))):
        assert alarm["mark"] not in shown  # whoever knows it could say that the alarm rang

    runs = _runs(server)
    for wrong in ("", "dpl_test:guessed", "dpl_before:guessed", "é"):
        await health.alarm_came_back(runs, AlarmIn(mark=wrong))
        assert not await server.sleeper.fall_asleep()
    await health.alarm_came_back(runs, AlarmIn(mark=alarm["mark"]))
    assert await _health(server) == {"status": "ok"}
    assert await server.sleeper.fall_asleep()
    await health.alarm_came_back(runs, AlarmIn(mark=alarm["mark"]))  # Vercel may deliver a message twice

    await server.the_worker_is_there()
    server.sleeper._rehearses_at = float("-inf")
    await server.sleeper.rehearse()
    assert len(server.vercel.alarms) == 1  # once for each version


async def test_an_alarm_that_never_comes_back_keeps_it_awake_and_is_sent_again(server: Server) -> None:
    await server.the_worker_is_there()
    await server.set(rehearsed_by=None)
    server.vercel.refuses = {"alarm"}
    await server.sleeper.rehearse()
    assert "Vercel answered 500." in (await _health(server))["staysOn"]
    assert not await server.sleeper.fall_asleep()

    server.vercel.refuses = set()
    for _ in range(2):
        server.sleeper._rehearses_at = float("-inf")
        await server.sleeper.rehearse()
    assert len(server.vercel.alarms) == 2
    assert len({alarm["mark"] for alarm in server.vercel.alarms}) == 1  # whichever arrives will do
    assert "Vercel answered" not in (await _health(server))["staysOn"]


@pytest.mark.parametrize(
    "why", ["due soon", "a person was just here", "a job for soon", "nobody could wake it", "a job runs"]
)
async def test_it_stays_awake(server: Server, why: str, monkeypatch: pytest.MonkeyPatch) -> None:
    await server.the_worker_is_there()
    if why == "due soon":
        server.due["at"] = utcnow() + timedelta(minutes=9)
    elif why == "a person was just here":
        monkeypatch.setattr(sleep, "QUIET_AFTER_A_PERSON", timedelta(minutes=5))
        await server.set(asked_at=utcnow() - timedelta(minutes=4))
    elif why == "a job for soon":
        await server.api.queue.defer(Job("work", {"name": "x"}, run_at=utcnow() + timedelta(minutes=9)))
    elif why == "nobody could wake it":
        await server.set(waker_seen_at=None)
    else:
        await server.api.queue.defer(Job("work", {"name": "x"}))
        async with server.sessions() as db:
            await db.execute(text("UPDATE procrastinate_jobs SET status = 'doing'"))
            await db.commit()
    assert not await server.sleeper.fall_asleep()
    assert (server.vercel.asked, server.vercel.alarms) == ([], [])
    assert (await server.row()).state == "awake"
    assert server.worker._begin.is_set()


@pytest.mark.parametrize(("refuses", "asked"), [("alarm", []), ("0", [0, 1])])
async def test_when_a_step_fails_it_stays_awake(server: Server, refuses: str, asked: list[int]) -> None:
    await server.the_worker_is_there()
    server.due["at"] = utcnow() + timedelta(hours=2)
    server.vercel.refuses = {refuses}
    with pytest.raises(VercelTrouble):
        await server.sleeper.fall_asleep()
    assert server.vercel.asked == asked  # it may have heard the 0, so it's told that the worker stays
    assert (await server.row()).state == "awake"
    assert server.worker._begin.is_set()


async def test_a_deployment_while_it_asks_for_none_leaves_one(server: Server) -> None:
    """The old process is told to end in that very moment, and what it asked for would hold for the next version."""
    await server.the_worker_is_there()
    asking = asyncio.Event()

    async def slowly(what: str) -> None:
        if what == "0":
            asking.set()
            await asyncio.sleep(60)

    server.vercel.before = slowly
    falling = asyncio.create_task(server.sleeper.fall_asleep())
    try:
        async with asyncio.timeout(10):
            await asking.wait()
    finally:
        falling.cancel()
        await asyncio.gather(falling, return_exceptions=True)
    assert falling.cancelled()
    assert server.vercel.asked == [0, 1]
    assert (await server.row()).state == "awake"


@asynccontextmanager
async def _at_work(server: Server) -> AsyncIterator[None]:
    working = asyncio.create_task(server.worker.run_worker(server.sleeper.env, concurrency=2))
    try:
        yield
    finally:
        working.cancel()
        await asyncio.gather(working, return_exceptions=True)


async def test_a_job_that_comes_while_it_falls_asleep_goes_back_in_the_queue(server: Server) -> None:
    """The worker may already have fetched it when its process ends."""
    server.worker.registry.tasks.pop("look")  # its jobs would be in the way
    await server.api.queue.defer(Job("work", {"name": "x"}))

    server.worker.hold_back()
    async with _at_work(server):
        await server.until("doing")
        await asyncio.sleep(0.1)
    await server.until("todo")
    assert server.ran == []

    server.worker.go_on()
    async with _at_work(server):
        await server.until()  # done, and cleared away
    assert server.ran == ["x"]


# The API itself


@asynccontextmanager
async def _api(vercel: FakeVercel, **settings: Any) -> AsyncIterator[tuple[FastAPI, httpx.AsyncClient]]:
    await _empty_database(postgres_url())
    app = create_app(pg_settings(**settings), outbound=vercel.transport)
    async with app.router.lifespan_context(app), await _client_for(app) as client:
        yield app, client


async def _asleep(app: FastAPI, vercel: FakeVercel) -> None:
    vercel.asked.clear()
    async with app.state.runs.sessionmaker() as db:
        await locked_state(db)
        await db.execute(update(WorkerState).values(state="asleep"))
        await db.commit()


async def test_a_look_at_a_corrected_run_wakes_it(tmp_path: Path) -> None:
    """It's queued after the run's end, in a transaction of its own (ADR 0062)."""
    vercel = FakeVercel()
    async with _api(vercel, **it_sleeps(tmp_path)) as (app, client):
        org, thread = await _bot_chat(client)
        run_id = await _send(client, thread, "From now on, never offer more than 10%.")
        async with app.state.runs.sessionmaker() as db:
            run = await db.get(Run, uuid.UUID(run_id))
            assert run is not None
            taught = {"signal": "told", "said": "never offer more than 10%", "status": "writing"}
            db.add(Lesson(org_id=run.org_id, bot_id=run.bot_id, run_id=run.id, thread_id=run.thread_id, **taught))
            await db.commit()
        await _asleep(app, vercel)
        assert (await client.post(f"{org}/runs/{run_id}/cancel")).json()["status"] == "cancelled"
        assert vercel.asked == [1]
        async with app.state.runs.sessionmaker() as db:
            waiting = await db.scalars(text("SELECT task_name FROM procrastinate_jobs WHERE status = 'todo'"))
            assert "suggest_lesson" in list(waiting)


async def test_a_yes_to_an_offer_moves_the_alarm(tmp_path: Path) -> None:
    """It makes a routine (ADR 0065), and the worker went to sleep before there was one."""
    vercel = FakeVercel()
    async with _api(vercel, **it_sleeps(tmp_path)) as (app, client):
        org, _ = await _bot_chat(client)
        sessions = app.state.runs.sessionmaker
        offers = []
        async with sessions() as db:
            bot, person = (await db.scalars(select(Bot))).one(), (await db.scalars(select(User))).one()
            for words in ("Summarise yesterday's new emails", "List the meetings I have today"):
                offer = Offer(org_id=bot.org_id, bot_id=bot.id, user_id=person.id, words=words, name=words)
                offer.asked_at, offer.cron, offer.timezone = [], "0 9 * * *", "Asia/Karachi"
                db.add(offer)
                offers.append(offer)
            await db.commit()
            wanted, unwanted = (str(offer.id) for offer in offers)

        await _asleep(app, vercel)
        assert (await client.post(f"{org}/offers/{unwanted}/answer", json={"answer": "no"})).status_code == 200
        assert vercel.asked == []

        assert (await client.post(f"{org}/offers/{wanted}/answer", json={"answer": "yes"})).status_code == 200
        assert vercel.asked == [1]
        (routine,) = (await client.get(f"{org}/routines")).json()
        next_due = JOBS.tasks["fire_routines"].next_due
        assert next_due is not None
        async with sessions() as db:
            alarm = await next_due(cast(JobEnv, None), db, utcnow())
        assert alarm is not None
        assert (alarm.astimezone(UTC), f"{alarm.astimezone(UTC):%H:%M}") == (
            datetime.fromisoformat(routine["nextRunAt"]),
            "04:00",  # nine in Karachi
        )


async def test_a_request_that_needs_the_worker_wakes_it_before_the_answer(tmp_path: Path) -> None:
    vercel = FakeVercel()
    async with _api(vercel, **it_sleeps(tmp_path)) as (app, client):
        org, thread = await _bot_chat(client)
        await _asleep(app, vercel)
        run_id = await _send(client, thread, "Hi Scout")
        assert vercel.asked == [1]
        assert (await client.get("/api/v1/auth/me")).json()["workerSleeps"]  # so the page says "Waking up…"

        await _asleep(app, vercel)  # nobody came: Stop doesn't need a worker
        assert (await client.post(f"{org}/runs/{run_id}/cancel")).json()["status"] == "cancelled"

        await _asleep(app, vercel)  # no job, but the alarm was set before there was a routine
        bot_id = (await client.get(f"{org}/bots")).json()[0]["id"]
        routine = {"botId": bot_id, "name": "News", "instructions": "Read it.", "cron": "*/15 * * * *"}
        made = await client.post(f"{org}/routines", json={**routine, "timezone": "UTC"})
        assert made.status_code == 201, made.text
        assert vercel.asked == [1]

        await _asleep(app, vercel)
        assert (await client.get(f"{thread}/messages")).status_code == 200
        renamed = await client.patch(f"{org}/routines/{made.json()['id']}", json={"name": "The news"})
        assert renamed.status_code == 200, renamed.text
        assert vercel.asked == []


async def test_a_change_of_slack_wakes_it_like_any_other_job(tmp_path: Path) -> None:
    """Slack itself is off here (ADR 0063), but its keys can still be removed."""
    vercel = FakeVercel()
    async with _api(vercel, **it_sleeps(tmp_path)) as (app, client):
        org, _thread = await _bot_chat(client)
        hub = app.state.runs.channels
        hub.slack.transport = FakeSlack().transport
        async with app.state.runs.sessionmaker() as db:
            slack = ChannelApp(kind="slack", external_id="T1/A1", org_id=uuid.UUID(org.rsplit("/", 1)[1]), name="Acme")
            slack.sealed_keys = hub.seal(SlackKeys(bot=BOT_KEY, app=APP_KEY))
            db.add(slack)
            await db.commit()
        await _asleep(app, vercel)
        assert (await client.delete(f"{org}/slack")).status_code == 204
        assert vercel.asked == [1]
        async with app.state.runs.sessionmaker() as db:
            waiting = await db.scalars(text("SELECT task_name FROM procrastinate_jobs WHERE status = 'todo'"))
            assert "refresh_channel_apps" in list(waiting)


async def test_more_requests_at_once_than_connections_wake_it_too(tmp_path: Path) -> None:
    """Each reads what it answers with after it saved, and holds that connection while it waits for the worker to be
    asked for, which takes one more."""
    vercel = FakeVercel()
    async with _api(vercel, **it_sleeps(tmp_path)) as (app, client):
        org, _thread = await _bot_chat(client)
        bot_id = (await client.get(f"{org}/bots")).json()[0]["id"]
        routine = {"botId": bot_id, "name": "News", "instructions": "Read it.", "cron": "0 9 * * *", "timezone": "UTC"}
        await app.state.runs.queue.waker.close()
        async with app.state.runs.sessionmaker() as db:
            await db.execute(update(WorkerState).values(state="asleep"))
            await db.commit()
        vercel.asked.clear()
        async with asyncio.timeout(waking.PATIENCE_SECONDS / 2):
            made = await asyncio.gather(*(client.post(f"{org}/routines", json=routine) for _ in range(16)))
        assert {answer.status_code for answer in made} == {201}
        assert vercel.asked == [1]


async def test_a_request_is_answered_when_vercel_is_not(tmp_path: Path) -> None:
    vercel = FakeVercel()
    vercel.refuses = {"1"}
    async with _api(vercel, **it_sleeps(tmp_path)) as (_app, client):
        _org, thread = await _bot_chat(client)
        await _send(client, thread, "Hi Scout")
        stopped = await client.get("/api/v1/health/worker")
        assert (stopped.status_code, stopped.json()["code"]) == (503, "worker_stopped")


@pytest.mark.parametrize("missing", ["worker_sleeps", "vercel_worker_token"])
async def test_without_the_setting_or_the_token_nothing_changes(
    missing: str, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    vercel = FakeVercel()
    settings = it_sleeps(tmp_path)
    del settings[missing]
    with caplog.at_level(logging.ERROR):
        async with _api(vercel, **settings) as (app, client):
            _org, thread = await _bot_chat(client)
            await _send(client, thread, "Hi Scout")
            assert isinstance(app.state.runs.queue, ProcrastinateQueue)
            async with app.state.runs.sessionmaker() as db:
                assert await db.scalar(select(WorkerState.id)) is None  # so a worker that could sleep never does
            stopped = await client.get("/api/v1/health/worker")
            assert stopped.status_code == 503  # nobody is there, as before
            hint = stopped.json()["detail"].removeprefix("No worker is running, so bots can't reply.").strip()
            assert hint == (waking.WHAT_TO_DO if missing == "vercel_worker_token" else "")
    assert vercel.asked == []
    assert ("VERCEL_WORKER_TOKEN" in caplog.text) == (missing == "vercel_worker_token")
