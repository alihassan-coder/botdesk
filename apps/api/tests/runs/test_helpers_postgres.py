"""Helpers (ADR 0047) across a restart, on real Postgres: the ones that had finished aren't asked again."""

import asyncio
import uuid

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from src.models import RunEvent, ToolExecution
from src.runtime.graph.helpers import STARTED_AGAIN
from tests.conftest import _empty_database, postgres_url, sign_up
from tests.runs.test_job_queue_postgres import _app, _runs
from tests.runs.test_runs_postgres import _send
from tests.support.helping import BOT, PretendWeb, a_bot_with_helpers, page, use


@pytest.fixture
async def empty() -> None:
    await _empty_database(postgres_url())


async def test_a_restart_in_the_middle_only_starts_the_unfinished_ones_again(empty: None) -> None:
    web = PretendWeb()
    before = a_bot_with_helpers("Xero", "Sage")
    stuck = asyncio.Event()

    async def sage_hangs(url: str) -> None:
        if url == page("Sage"):
            stuck.set()
            await asyncio.sleep(120)

    web.before_read = sage_hangs
    async with _app() as (app, client):
        use(_runs(app), before, web)
        me = await sign_up(client)
        org = f"/api/v1/orgs/{me['organizations'][0]['id']}"
        bot = (await client.post(f"{org}/bots", json={"name": BOT})).json()
        chat = (await client.post(f"{org}/threads/dm", json={"botId": bot["id"]})).json()
        thread = f"{org}/threads/{chat['id']}"
        run_id = await _send(client, thread, "Compare Xero and Sage")
        async with asyncio.timeout(60):
            await stuck.wait()
            await _until_finished(app, run_id, "Xero")
        signed_in = httpx.Cookies(client.cookies)
    assert before.asked("Xero") == 3 and before.asked("Sage") == 2

    after = a_bot_with_helpers("Xero", "Sage")
    web.before_read = None
    async with _app() as (app, client):
        client.cookies = signed_in
        use(_runs(app), after, web)
        await _runs(app).wait_until_idle()
        assert (await client.get(f"{org}/runs/{run_id}")).json()["status"] == "succeeded"
        assert after.asked("Xero") == 0  # paid for once
        assert after.asked("Sage") == 3
        told = str(after.prompts[BOT][-1][-1].content)
        assert "£16 a month ([Xero]" in told and "£16 a month ([Sage]" in told
        async with app.state.sessionmaker() as db:
            rows = list(await db.scalars(select(ToolExecution).where(ToolExecution.run_id == uuid.UUID(run_id))))
    assert [row.error for row in rows if row.status != "succeeded"] == [STARTED_AGAIN]


async def _until_finished(app: FastAPI, run_id: str, name: str) -> None:
    for _ in range(300):
        async with app.state.sessionmaker() as db:
            events = await db.scalars(
                select(RunEvent).where(RunEvent.run_id == uuid.UUID(run_id), RunEvent.kind == "helpers_updated")
            )
            changed = [helper for event in events for helper in event.payload["helpers"]]
        if any(helper["lookingFor"].startswith(name) and helper["status"] == "done" for helper in changed):
            await asyncio.sleep(0.5)  # LangGraph saves its finding just after its last event
            return
        await asyncio.sleep(0.1)
    raise AssertionError(f"{name}'s helper never finished")
