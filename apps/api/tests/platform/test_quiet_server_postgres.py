"""An API that nobody asks leaves its database alone (ADR 0061), so that one that counts its hours falls asleep.
Seen the way Neon looks: sessions that come and go, and when each one's state last changed."""

import asyncio
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

import psycopg
import pytest

from src.controllers import thread_controller
from src.core.config import Settings
from src.main import create_app
from src.runtime import event_bus
from src.runtime.runner import RunManager
from tests.conftest import Postgres, _client_for, _empty_database, pg_settings, postgres_url
from tests.runs.test_runs_postgres import _bot_chat

pytestmark = pytest.mark.postgres

_SESSIONS = """
    SELECT pid, state_change, query FROM pg_stat_activity
     WHERE datname = %s AND backend_type = 'client backend' AND pid <> pg_backend_pid() ORDER BY pid
"""


@asynccontextmanager
async def _watching() -> AsyncIterator[Callable[[], Awaitable[list[Any]]]]:
    """What another connection sees of the test database's sessions."""
    url = Settings(database_url=postgres_url(), _env_file=None).direct_url
    async with await psycopg.AsyncConnection.connect(url, autocommit=True) as connection:

        async def look() -> list[Any]:
            return await (await connection.execute(_SESSIONS, (connection.info.dbname,))).fetchall()

        yield look


async def _until(true: Callable[[], Awaitable[bool]]) -> None:
    async with asyncio.timeout(10):
        while not await true():  # noqa: ASYNC110 - another process's state
            await asyncio.sleep(0.05)


async def test_an_api_nobody_asks_sends_no_query_and_opens_no_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(event_bus.listen_to_postgres, "__kwdefaults__", {"ping_seconds": 0.2})
    await _empty_database(postgres_url())
    app = create_app(pg_settings(worker_mode="separate"))
    async with app.router.lifespan_context(app), await _client_for(app) as client, _watching() as look:
        runs: RunManager = app.state.runs

        async def nobody() -> bool:
            return await look() == []

        await _until(nobody)  # it started without the database (sessions of the test before this one say goodbye)

        assert (await client.get("/api/v1/health/database")).status_code == 200
        before = await look()
        assert before
        for _ in range(3):
            assert (await client.get("/api/v1/health")).status_code == 200
        await asyncio.sleep(2)  # ten pings long
        assert await look() == before

        async def listening() -> bool:
            return any("LISTEN" in query or query == "SELECT 1" for _, _, query in await look())

        with runs.bus.listen(uuid.uuid4()):
            await _until(listening)

        async def as_before() -> bool:
            return await look() == before

        await _until(as_before)  # the last one left, and so did the connection


async def test_what_is_saved_while_the_connection_opens_is_not_missed(
    pg: Postgres, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first look at a chat opens the connection. An event another process saves meanwhile wakes the stream anyway:
    everyone reads again once it listens."""
    monkeypatch.setattr(thread_controller, "RECHECK_SECONDS", 60.0)  # only a wake-up can do it
    settings = pg_settings()
    bus = event_bus.EventBus()
    listener = asyncio.create_task(event_bus.listen_to_postgres(settings.direct_url, bus))
    try:
        _org, thread = await _bot_chat(pg.client)
        thread_id = uuid.UUID(thread.rsplit("/", 1)[1])
        with bus.listen(thread_id) as wake_up:
            async with asyncio.timeout(10):
                await wake_up.wait()  # it's connected now, and said "look again"
                wake_up.clear()
                async with await psycopg.AsyncConnection.connect(settings.direct_url, autocommit=True) as other:
                    await other.execute("SELECT pg_notify('botdesk_run_events', %s)", (str(thread_id),))
                await wake_up.wait()
    finally:
        listener.cancel()
        await asyncio.gather(listener, return_exceptions=True)
