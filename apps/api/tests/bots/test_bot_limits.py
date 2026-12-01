"""A bot's own limits per task (steps and minutes): set by owners and admins, taken by its new runs,
and by Continue; empty (0 to clear) means the server's."""

import uuid

import httpx
from fastapi import FastAPI
from sqlalchemy import select

from src.models import Run
from tests.conftest import TEST_SETTINGS, FakeProviders, api_client
from tests.skills.test_skills import _member, _org


async def _bot(client: httpx.AsyncClient, org: str, **fields: object) -> dict[str, object]:
    created = await client.post(f"{org}/bots", json={"name": "Scout", **fields})
    assert created.status_code == 201, created.text
    bot: dict[str, object] = created.json()
    return bot


async def _new_run(app: FastAPI, client: httpx.AsyncClient, org: str, bot_id: object) -> Run:
    thread = (await client.post(f"{org}/threads/dm", json={"botId": bot_id})).json()
    sent = (await client.post(f"{org}/threads/{thread['id']}/messages", json={"text": "Hi"})).json()
    async with app.state.sessionmaker() as db:
        run: Run | None = await db.scalar(select(Run).where(Run.id == uuid.UUID(sent["runIds"][0])))
    assert run is not None
    return run


async def test_an_admin_gives_a_bot_its_own_limits_and_its_runs_take_them() -> None:
    async with api_client(TEST_SETTINGS, FakeProviders()) as (app, client):
        await _limits_reach_runs(app, client)


async def _limits_reach_runs(app: FastAPI, client: httpx.AsyncClient) -> None:
    org = await _org(client)
    bot = await _bot(client, org, maxSteps=40, maxMinutes=30)
    assert (bot["maxSteps"], bot["maxMinutes"]) == (40, 30)

    run = await _new_run(app, client, org, bot["id"])
    assert (run.max_steps, run.max_seconds) == (40, 30 * 60)

    cleared = await client.patch(f"{org}/bots/{bot['id']}", json={"maxSteps": 0, "maxMinutes": 0})
    assert (cleared.json()["maxSteps"], cleared.json()["maxMinutes"]) == (None, None)
    run = await _new_run(app, client, org, bot["id"])
    assert (run.max_steps, run.max_seconds) == (TEST_SETTINGS.run_max_steps, TEST_SETTINGS.run_max_seconds)


async def test_limits_have_bounds(client: httpx.AsyncClient) -> None:
    org = await _org(client)
    bot = await _bot(client, org)
    assert (await client.patch(f"{org}/bots/{bot['id']}", json={"maxSteps": 201})).status_code == 422
    assert (await client.patch(f"{org}/bots/{bot['id']}", json={"maxMinutes": 121})).status_code == 422
    assert (await client.patch(f"{org}/bots/{bot['id']}", json={"maxSteps": -1})).status_code == 422


async def test_members_see_limits_but_dont_change_them(client: httpx.AsyncClient) -> None:
    org = await _org(client)
    bot = await _bot(client, org, maxSteps=40)
    await _member(client, org)

    assert (await client.get(f"{org}/bots/{bot['id']}")).json()["maxSteps"] == 40
    refused = await client.patch(f"{org}/bots/{bot['id']}", json={"maxSteps": 80})
    assert refused.status_code == 403
    assert "limits" in refused.json()["detail"]
    # The editor sends every field back: the same limits are no change.
    same = await client.patch(f"{org}/bots/{bot['id']}", json={"name": "Scout 2", "maxSteps": 40})
    assert same.status_code == 200, same.text
    assert (await client.post(f"{org}/bots", json={"name": "Mine", "maxSteps": 5})).status_code == 403
