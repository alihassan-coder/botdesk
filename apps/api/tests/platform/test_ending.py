"""What is still going on when something ends: nothing may be left behind, and nothing may be waited for for ever."""

import asyncio
import itertools
import sqlite3
import threading
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from src.core.database import _LetsGo, create_engine, create_sessionmaker
from src.core.tasks import until_empty, until_ended

# About a second in the database, and no table is locked meanwhile.
SLOW = text("WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 5000000) SELECT max(i) FROM n")
# The same with a table, as the outbox and the listener ask: something is still to be fetched when it's done.
HALFWAY = [
    f"UPDATE halfway SET v = ({SLOW}) RETURNING id",  # noqa: S608  (our own words)
    f"SELECT id, ({SLOW}) FROM halfway",  # noqa: S608
]


async def test_whoever_waits_is_cancelled_only_once_they_have_ended() -> None:
    cancelled: list[str] = []

    async def takes_leave(name: str) -> None:
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            cancelled.append(name)
            await asyncio.sleep(0.05)
            cancelled.append(f"{name} ended")
            raise

    tasks = [asyncio.create_task(takes_leave(name)) for name in ("a", "b")]
    await asyncio.sleep(0)
    for task in tasks:
        task.cancel()
    waiting = asyncio.create_task(until_ended(tasks))
    for _ in range(3):
        await asyncio.sleep(0.005)
        waiting.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiting
    assert cancelled == ["a", "b", "a ended", "b ended"]


async def test_what_they_ended_with_is_no_concern_here() -> None:
    async def fails() -> None:
        raise RuntimeError("No.")

    task = asyncio.create_task(fails())
    await until_ended([task])
    await until_ended([])
    assert isinstance(task.exception(), RuntimeError)


async def test_waiting_in_the_very_turn_the_last_one_ended(monkeypatch: pytest.MonkeyPatch) -> None:
    """It's still in the set then. A loop around `gather` went round for ever, and nothing else could go on."""
    tasks: set[asyncio.Task[None]] = set()
    task = asyncio.create_task(asyncio.sleep(0))
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    while not task.done():  # noqa: ASYNC110 (the very turn is what matters)
        await asyncio.sleep(0)
    assert tasks
    rounds, gather = itertools.count(1), asyncio.gather

    def counted(*waited_for: Any, **how: Any) -> Any:
        assert next(rounds) < 100
        return gather(*waited_for, **how)

    monkeypatch.setattr(asyncio, "gather", counted)
    await until_empty(tasks)
    assert not tasks


async def cancelled_halfway(engine: AsyncEngine, statement: str, times: int) -> None:
    """The database works on it while whoever asked is cancelled. Afterwards somebody else can write."""
    async with engine.begin() as db:
        await db.execute(text("CREATE TABLE halfway (id INTEGER PRIMARY KEY, v INTEGER)"))
        await db.execute(text("INSERT INTO halfway VALUES (1, 0), (2, 0)"))

    async def work() -> None:
        async with engine.connect() as db:
            await db.execute(text(statement))
            await db.commit()

    task = asyncio.create_task(work())
    await asyncio.sleep(0.2)
    for _ in range(times):
        task.cancel()
        await asyncio.sleep(0.01)
    with pytest.raises(asyncio.CancelledError) as kept:  # and with it everything that was going on
        await task
    async with engine.begin() as db:
        await db.execute(text("UPDATE halfway SET v = 1"))
    del kept


@pytest.mark.parametrize("times", [1, 2])
@pytest.mark.parametrize("statement", HALFWAY, ids=["update", "select"])
async def test_what_was_cancelled_halfway_locks_nothing(tmp_path: Path, statement: str, times: int) -> None:
    """SQLite's file stayed locked for everybody, until Python happened to clean up. The connection's thread ends."""
    before = set(threading.enumerate())
    engine = create_engine(f"sqlite+aiosqlite:///{tmp_path.as_posix()}/halfway.db")
    await cancelled_halfway(engine, statement, times)
    await engine.dispose()
    for thread in set(threading.enumerate()) - before:
        await asyncio.to_thread(thread.join, 5)
        assert not thread.is_alive()


def test_a_connection_can_be_closed_twice() -> None:
    """As it is when its work is cancelled twice. An error there would keep its thread going for ever."""
    connection = sqlite3.connect(":memory:", factory=_LetsGo)
    cursor = connection.cursor().execute("SELECT 1 UNION SELECT 2")
    connection.close()
    connection.close()
    with pytest.raises(sqlite3.ProgrammingError):
        cursor.fetchone()


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")  # its answer comes too late
def test_a_server_on_sqlite_ends_while_a_connection_is_being_closed(tmp_path: Path) -> None:
    """Work that was cancelled twice leaves its connection closing by itself, and the end of the process cancels that
    too. The connection then waited for an answer from a thread that had ended."""

    async def serve() -> None:
        sessions = create_sessionmaker(create_engine(f"sqlite+aiosqlite:///{tmp_path.as_posix()}/closing.db"))

        async def work() -> None:
            async with sessions() as db:
                await db.execute(SLOW)

        task = asyncio.create_task(work())
        await asyncio.sleep(0.1)
        task.cancel()
        await asyncio.sleep(0.01)
        task.cancel()
        await asyncio.wait([task])

    before = set(threading.enumerate())
    server = threading.Thread(target=lambda: asyncio.run(serve()), daemon=True)
    server.start()
    server.join(10)
    assert not server.is_alive()
    for thread in set(threading.enumerate()) - before:  # the database's own
        thread.join(10)
