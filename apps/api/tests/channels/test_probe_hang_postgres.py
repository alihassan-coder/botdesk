"""TEMPORARY: the same on Postgres, as a real server runs."""

import asyncio
import os

import pytest

from src.channels import outbox
from src.channels.listener import AppLine
from tests.channels.test_probe_hang import rounds
from tests.conftest import _empty_database, pg_settings, postgres_url
from tests.support import probe
from tests.support.slack_fake import until
from tests.support.slack_office import slack_office

pytestmark = pytest.mark.skipif(not os.environ.get("PROBE"), reason="only in the probe's workflow")
TIMES = int(os.environ.get("PROBE_TIMES", "150"))


@pytest.fixture(autouse=True)
def watched(monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> None:
    monkeypatch.setattr(outbox, "WORKING", ())
    probe.watch()
    probe.about["test"] = request.node.name


@pytest.mark.parametrize("time", range(TIMES))
async def test_left_early_on_postgres(time: int, monkeypatch: pytest.MonkeyPatch) -> None:
    began = asyncio.Event()
    stop = AppLine.stop

    async def stops(self: AppLine) -> None:
        began.set()
        await stop(self)

    monkeypatch.setattr(AppLine, "stop", stops)
    await _empty_database(postgres_url())
    async with slack_office(pg_settings(), live=True) as office:
        assert (await office.client.delete(f"{office.org}/slack")).status_code == 204
        if time % 2:
            await until(lambda: office.slack.lines[-1].closed)
        else:
            await began.wait()
            for _ in range(time % 40):
                await asyncio.sleep(0)


def test_the_mechanism_alone_on_postgres() -> None:
    from src.core.config import Settings

    url = Settings(database_url=postgres_url(), _env_file=None).sqlalchemy_url
    probe.write("summary", f"Postgres, nothing of BotDesk: {rounds(url, 300)}")
