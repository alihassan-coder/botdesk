"""TEMPORARY: the server's clock comes round all the time (`pytest -p tests.support.probe_clock`)."""

import time
from datetime import datetime
from typing import Any

import pytest
from croniter import croniter

EVERY = {"*/10 * * * *": 0.25, "* * * * *": 1.0}


class Often:
    def __init__(self, cron: str, start: datetime) -> None:
        self.every, self.real = EVERY.get(cron), croniter(cron, start)

    def get_next(self, kind: Any) -> Any:
        return time.time() + self.every if self.every else self.real.get_next(kind)


@pytest.fixture(autouse=True)
def the_clock_comes_round_all_the_time(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.jobs import local

    monkeypatch.setattr(local, "croniter", Often)
