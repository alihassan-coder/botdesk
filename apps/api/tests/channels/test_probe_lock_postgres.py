"""TEMPORARY: a line's work on Postgres, cancelled at every moment. Is a lock, a transaction or a connection left?"""

import asyncio
import os
from datetime import timedelta

import pytest
from sqlalchemy import select, text

from src.channels import outbox
from src.channels.listener import AppLine
from src.models import ChannelApp
from tests.conftest import _empty_database, pg_settings, postgres_url
from tests.support.slack_office import slack_office

pytestmark = pytest.mark.skipif(not os.environ.get("PROBE_OUT"), reason="only in the probe")
IDLE = text(
    "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND pid <> pg_backend_pid() "
    "AND state LIKE 'idle in transaction%' AND now() - state_change > interval '0.25 s'"
)


@pytest.mark.parametrize("times", [1, 2])
async def test_cancelled_at_every_moment(times: int, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(outbox, "WORKING", ())
    await _empty_database(postgres_url())
    async with slack_office(pg_settings(), live=True) as office:
        async with office.db() as db:
            app = (await db.scalars(select(ChannelApp))).one()
        line = AppLine(office.runs, office.door, app)
        cancelled = 0
        for number in range(600):
            work = line._note(timedelta(0)) if number % 2 else line._load_conversations()
            task = asyncio.create_task(work)
            await asyncio.sleep((number % 60) * 0.0001)
            for _ in range(times):
                task.cancel()
                await asyncio.sleep(0)
            await asyncio.wait([task])
            cancelled += task.cancelled()
            async with office.db() as db:
                await db.execute(text("SET LOCAL lock_timeout = '2s'"))
                await db.execute(text("UPDATE channel_apps SET name = name"))
                await db.commit()
        await asyncio.sleep(0.6)
        async with office.db() as db:
            idle = await db.scalar(IDLE)
        out = office.app.state.engine.pool.checkedout()
        print(f"@@ postgres, cancelled {times}x: {cancelled} of 600, idle in transaction {idle}, checked out {out}")
        assert idle == 0
        assert out <= 1
