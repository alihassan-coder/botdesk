"""TEMPORARY: how often the teardown hangs, and where."""

import asyncio
import os
import random
import time as clock
from pathlib import Path
from typing import Any

import aiosqlite
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from src.channels import outbox
from src.channels.listener import AppLine
from src.core.database import create_engine, create_sessionmaker
from tests.support import probe
from tests.support.slack_fake import until
from tests.support.slack_office import live_office

pytestmark = pytest.mark.skipif(not os.environ.get("PROBE"), reason="only in the probe's workflow")
TIMES = int(os.environ.get("PROBE_TIMES", "400"))


@pytest.fixture(autouse=True)
def watched(monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> None:
    monkeypatch.setattr(outbox, "WORKING", ())
    probe.watch()
    probe.about["test"] = request.node.name


@pytest.mark.parametrize("time", range(TIMES))
async def test_as_it_is(tmp_path: Path, time: int) -> None:
    async with live_office(tmp_path) as office:
        assert (await office.client.delete(f"{office.org}/slack")).status_code == 204
        await until(lambda: office.slack.lines[-1].closed)


@pytest.mark.parametrize("time", range(TIMES))
async def test_on_a_slow_disk(tmp_path: Path, time: int, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test and code as they are; only the disk takes up to 30 ms, as on a busy machine."""
    real: Any = aiosqlite.Connection._execute

    async def slowly(self: Any, work: Any, *args: Any, **extra: Any) -> Any:
        def later(*args: Any, **extra: Any) -> Any:
            clock.sleep(random.random() * 0.03)  # noqa: S311
            return work(*args, **extra)

        return await real(self, later, *args, **extra)

    async with live_office(tmp_path) as office:
        monkeypatch.setattr(aiosqlite.Connection, "_execute", slowly)
        assert (await office.client.delete(f"{office.org}/slack")).status_code == 204
        await until(lambda: office.slack.lines[-1].closed)


@pytest.mark.parametrize("time", range(TIMES))
async def test_left_early(tmp_path: Path, time: int, monkeypatch: pytest.MonkeyPatch) -> None:
    """The second cancel at each step of `stop()`: `time % 40` turns of the loop after it began."""
    began = asyncio.Event()
    stop = AppLine.stop

    async def stops(self: AppLine) -> None:
        began.set()
        await stop(self)

    monkeypatch.setattr(AppLine, "stop", stops)
    async with live_office(tmp_path) as office:
        assert (await office.client.delete(f"{office.org}/slack")).status_code == 204
        await began.wait()
        for _ in range(time % 40):
            await asyncio.sleep(0)


async def _twice_cancelled(engine: AsyncEngine, turns: int, wait: float) -> None:
    sessions = create_sessionmaker(engine)

    async def work() -> None:
        async with sessions() as db:
            while True:
                await db.execute(text("UPDATE probe SET n = n + 1"))
                await db.commit()

    task = asyncio.create_task(work(), name="work")
    await asyncio.sleep(random.random() * 0.02)  # noqa: S311
    task.cancel()
    for _ in range(turns):
        await asyncio.sleep(0)
    task.cancel()
    await asyncio.wait({task})
    left = asyncio.all_tasks() - {asyncio.current_task()}
    if wait and left:
        _, going = await asyncio.wait(left, timeout=wait)
        if going:
            probe.write("leaked", f"LEAKED {turns}", *[line for each in going for line in probe.where(each)])


def rounds(url: str, times: int) -> dict[str, int]:
    """Nothing of BotDesk in it: a session cancelled twice, and the loop torn down at once, or three seconds later."""
    found = {"rounds": 0, "hung": 0}

    async def table() -> None:
        engine = create_engine(url)
        async with engine.begin() as connection:
            await connection.execute(text("DROP TABLE IF EXISTS probe"))
            await connection.execute(text("CREATE TABLE probe (n INTEGER)"))
            await connection.execute(text("INSERT INTO probe VALUES (0)"))
        await engine.dispose()

    async def once(turns: int, wait: float) -> None:
        engine = create_engine(url)
        await _twice_cancelled(engine, turns, wait)
        if turns % 2:
            await engine.dispose()

    asyncio.run(table())
    for time in range(times):
        found["rounds"] += 1
        try:
            asyncio.run(once(time % 8, 8.0 if time % 10 == 9 else 0.0))
        except AssertionError:
            found["hung"] += 1
    return found


def test_the_mechanism_alone_of_equal_ids() -> None:
    """How often did the pretend Slack give two messages one id, when they're written an hour ago in one go?"""
    from tests.support.slack_fake import FakeSlack

    before = after = 0
    for _ in range(3000):
        slack, ids = FakeSlack(), []
        for number in range(60):
            ids.append(int((clock.time() - 1200) * 1_000_000))
            slack.says("U0SARA", f"Reply {number}", thread="1.0", ago=1200, deliver=False)
        before += len(set(ids)) < 60
        after += len({each["ts"] for each in slack.conversations["D0SARA"]}) < 60
    probe.write("summary", f"of 3000 times sixty messages, two had one id: {before} before, {after} now")


@pytest.mark.parametrize("part", range(4))
def test_the_mechanism_alone(tmp_path: Path, part: int) -> None:
    probe.SECONDS = 1.0
    found: dict[str, Any] = rounds(f"sqlite+aiosqlite:///{tmp_path.as_posix()}/probe.db", 100)
    probe.write("summary", f"SQLite, nothing of BotDesk: {found}")
