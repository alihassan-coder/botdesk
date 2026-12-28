"""TEMPORARY: repeats of the test that found the database locked."""

import os
from pathlib import Path

import pytest

from src.channels import outbox
from tests.channels import test_slack_live as live

pytestmark = [
    pytest.mark.skipif(not os.environ.get("PROBE_OUT"), reason="only in the probe"),
    pytest.mark.parametrize("time", range(int(os.environ.get("PROBE_TIMES", "1")))),
]


@pytest.fixture(autouse=True)
def no_working_line(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(outbox, "WORKING", ())


async def test_new_keys(tmp_path: Path, time: int) -> None:
    await live.test_new_keys_close_the_old_line_first(tmp_path)
