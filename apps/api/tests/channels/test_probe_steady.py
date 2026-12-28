"""TEMPORARY: repeats of the test of the silent bus, as it was and as it is."""

import asyncio
import importlib
import os
import uuid
from collections.abc import Awaitable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from src.channels import outbox
from src.channels.outbox import Pump
from src.jobs import local
from tests.channels import test_slack_live as new

OLD = Path(__file__).with_name("old_live.py").exists()
old: Any = importlib.import_module("tests.channels.old_live") if OLD else None
OUT = os.environ.get("PROBE_OUT")
pytestmark = [
    pytest.mark.skipif(not (OLD and OUT), reason="only in the probe"),
    pytest.mark.parametrize("time", range(int(os.environ.get("PROBE_TIMES", "1")))),
]
pump = new.pump


@pytest.fixture(autouse=True)
def no_working_line(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(outbox, "WORKING", ())


@pytest.fixture
def ticking(monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.support import probe_clock

    monkeypatch.setattr(local, "croniter", probe_clock.Often)


@pytest.fixture
def slow(monkeypatch: pytest.MonkeyPatch, time: int) -> None:
    look = Pump.wake_jobs

    async def slowly(self: Pump) -> None:
        await asyncio.sleep((0.1, 0.2, 0.4)[time % 3])
        await look(self)

    monkeypatch.setattr(Pump, "wake_jobs", slowly)


async def noted(name: str, test: Awaitable[None]) -> None:
    began, how = datetime.now(UTC), "FAILED"
    try:
        await test
        how = "passed"
    finally:
        line = f"{name} {how} {began:%H:%M:%S.%f} to {datetime.now(UTC):%H:%M:%S.%f}\n"
        (Path(str(OUT)) / f"{uuid.uuid4().hex}.log").write_text(line)


def the_old(folder: Path) -> Awaitable[None]:
    return old.test_what_the_bus_did_not_hear_goes_out_once_it_is_back(folder)  # type: ignore[no-any-return]


async def test_old_as_it_is(tmp_path: Path, time: int) -> None:
    await noted("old-as-it-is", the_old(tmp_path))


async def test_new_as_it_is(tmp_path: Path, pump: list[Pump], time: int) -> None:
    await noted("new-as-it-is", new.test_what_the_bus_did_not_hear_goes_out_once_it_is_back(tmp_path, pump))


async def test_old_forced(tmp_path: Path, ticking: None, time: int) -> None:
    await noted("old-forced", the_old(tmp_path))


async def test_new_forced(tmp_path: Path, ticking: None, pump: list[Pump], time: int) -> None:
    await noted("new-forced", new.test_what_the_bus_did_not_hear_goes_out_once_it_is_back(tmp_path, pump))


async def test_old_slow(tmp_path: Path, slow: None, time: int) -> None:
    await noted(f"old-slow-{(100, 200, 400)[time % 3]}ms", the_old(tmp_path))


async def test_new_slow(tmp_path: Path, slow: None, pump: list[Pump], time: int) -> None:
    name = f"new-slow-{(100, 200, 400)[time % 3]}ms"
    await noted(name, new.test_what_the_bus_did_not_hear_goes_out_once_it_is_back(tmp_path, pump))


@pytest.mark.parametrize(
    ("told", "times", "wait"), [("by name", 3, 0.05), ("that something was missed", 3, 0.05), ("by name", 1, 600.0)]
)
async def test_refused(
    tmp_path: Path, pump: list[Pump], monkeypatch: pytest.MonkeyPatch, told: str, times: int, wait: float, time: int
) -> None:
    again = new.test_what_the_pump_could_not_look_up_goes_out_soon_after(tmp_path, pump, monkeypatch, told, times, wait)
    await noted(f"refused-{times}-times", again)
