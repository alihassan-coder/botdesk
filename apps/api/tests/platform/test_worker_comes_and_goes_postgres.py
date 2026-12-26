"""The whole of it, as a person sees it (ADR 0061): a server whose worker goes when it's quiet answers every message,
whenever it's written, and does what's due. Vercel is a fake one that starts and ends real workers, a little late and
not always the way one would like."""

import asyncio
import random
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from src.core.config import Settings
from src.core.database import create_engine, create_sessionmaker
from src.core.secrets import build_secret_box
from src.jobs import sleep, waking
from src.jobs.background import background
from src.jobs.postgres import ProcrastinateQueue
from src.jobs.sleep import sleeping
from src.main import create_app
from src.models import WorkerState
from src.runtime.memory import NoMemory
from tests.conftest import _client_for, _empty_database, pg_settings, postgres_url
from tests.runs.test_runs_postgres import _bot_chat, _send, _wait_for_status
from tests.support.vercel_fake import FakeVercel, it_sleeps
from tests.tools.test_approvals_postgres import SEND, _chat, _pending

pytestmark = pytest.mark.postgres


class Host:
    """Starts a worker when it's asked for one, and ends the one there is some time after it's asked for none. Asked
    for one again before that, it either leaves the old one alone or starts another beside it."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.vercel = FakeVercel()
        self.vercel.before = self._hear
        self.vercel.rings = self._ring
        self.web: httpx.AsyncClient | None = None  # the web service's way to the API
        self.chance = random.Random(61)  # noqa: S311 - not a secret
        self.wanted = 0
        self.starts = 0
        self._workers: list[asyncio.Task[None]] = []
        self._ending: list[asyncio.Task[None]] = []
        self._ringing: list[asyncio.Task[None]] = []

    def _ring(self, alarm: dict[str, Any]) -> None:
        """Only an alarm that rings at once: the others are for minutes from now."""
        if "mark" in alarm:
            self._ringing.append(asyncio.create_task(self._receive(alarm)))

    async def _receive(self, alarm: dict[str, Any]) -> None:
        """`apps/web/src/app/queues/wake-worker`."""
        await asyncio.sleep(self.chance.random() * 0.2)
        await self._hear("1")
        assert self.web is not None
        answer = await self.web.post("/api/v1/health/worker/alarm", json={"mark": alarm["mark"]})
        assert answer.status_code == 204, answer.text

    async def _hear(self, what: str) -> None:
        if what == "0":
            self._ending.append(asyncio.create_task(self._end(self._working())))
        elif what == "1" and self.wanted == 0 and self._still_there() and self.chance.random() < 0.5:
            self._ending.pop().cancel()
        elif what == "1" and (self.wanted == 0 or not self._working()):
            self._start()
        if what != "alarm":
            self.wanted = int(what)

    def _still_there(self) -> bool:
        """The old one was to end, and hasn't been told yet."""
        return bool(self._ending and not self._ending[-1].done() and self._working())

    def _working(self) -> list[asyncio.Task[None]]:
        return [worker for worker in self._workers if not worker.done()]

    def _start(self) -> None:
        self.starts += 1
        self._workers.append(asyncio.create_task(self._work()))

    async def _end(self, workers: list[asyncio.Task[None]]) -> None:
        await asyncio.sleep(self.chance.random() * 0.4)
        for worker in workers:
            worker.cancel()  # like SIGTERM: what runs gets a moment, then goes back in the queue

    async def _work(self) -> None:
        """`src/worker.py`, without its signals."""
        engine = create_engine(self.settings.sqlalchemy_url)
        sessions = create_sessionmaker(engine)
        try:
            async with background(
                self.settings,
                sessions,
                NoMemory(),
                build_secret_box(self.settings),
                role="worker",
                shutdown_seconds=0.5,
            ) as env:
                assert isinstance(env.queue, ProcrastinateQueue)
                async with sleeping(env, env.queue, self.vercel.transport):
                    await env.queue.run_worker(env, concurrency=2)
        finally:
            await engine.dispose()

    async def close(self) -> None:
        for task in (tasks := [*self._ringing, *self._ending, *self._workers]):
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


@pytest.fixture
def quickly(monkeypatch: pytest.MonkeyPatch) -> None:
    """Minutes become tenths of a second."""
    monkeypatch.setattr(sleep, "LOOK_EVERY", 0.05)
    monkeypatch.setattr(sleep, "TRY_AGAIN_AFTER", 0.2)
    monkeypatch.setattr(sleep, "QUIET_AFTER_A_PERSON", timedelta(seconds=0.4))
    monkeypatch.setattr(sleep, "QUIET_AFTER_TIMED_WORK", timedelta(seconds=0.2))
    monkeypatch.setattr(sleep, "ENDS_WITHIN", 3.0)
    monkeypatch.setattr(sleep, "ASK_EVERY", 0.1)
    monkeypatch.setattr(sleep, "SETTLES_WITHIN", 0.3)
    monkeypatch.setattr(waking, "NOTICED_EVERY", timedelta(0))


@asynccontextmanager
async def _server(tmp_path: Path, **changes: Any) -> AsyncIterator[tuple[FastAPI, httpx.AsyncClient, Host]]:
    await _empty_database(postgres_url())
    settings = pg_settings(**{**it_sleeps(tmp_path), **changes})
    host = Host(settings)
    app = create_app(settings, outbound=host.vercel.transport)
    async with app.router.lifespan_context(app), await _client_for(app) as client:
        host.web = client
        try:
            yield app, client, host
        finally:
            await host.close()


async def _state(app: FastAPI) -> str | None:
    async with app.state.runs.sessionmaker() as db:
        state: str | None = await db.scalar(select(WorkerState.state))
        return state


async def _asleep(app: FastAPI) -> None:
    async with asyncio.timeout(30):
        while await _state(app) != "asleep":  # noqa: ASYNC110 - another process's state
            await asyncio.sleep(0.02)


@pytest.mark.usefixtures("quickly")
async def test_every_message_is_answered_whenever_it_is_written(tmp_path: Path) -> None:
    async with _server(tmp_path) as (app, client, host):
        org, thread = await _bot_chat(client)
        for turn in range(12):
            run_id = await _send(client, thread, f"Hi Scout, {turn}")
            async with asyncio.timeout(30):
                await _wait_for_status(client, org, run_id, "succeeded")
            if turn % 3 == 0:
                await _asleep(app)
            else:  # around the time it falls asleep
                await asyncio.sleep(0.2 + host.chance.random() * 0.8)
        assert host.starts > 3


@pytest.mark.usefixtures("quickly")
async def test_an_answer_to_an_approval_wakes_it(tmp_path: Path) -> None:
    async with _server(tmp_path) as (app, client, _host):
        org, thread = await _chat(client)
        run_id = await _send(client, thread, SEND)
        await _wait_for_status(client, org, run_id, "waiting_approval")
        await _asleep(app)  # it holds no job, however long the person takes

        (approval,) = await _pending(client, org)
        async with app.state.runs.sessionmaker() as db:
            alarm = await db.scalar(select(WorkerState.alarm_at))
        assert alarm is not None  # its question ends some day
        decided = await client.post(f"{org}/approvals/{approval['id']}/decide", json={"decision": "approve"})
        assert decided.status_code == 200, decided.text
        await _wait_for_status(client, org, run_id, "succeeded")
