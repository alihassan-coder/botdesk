"""Continue (a run that stopped at its limit), in real runs on SQLite: it goes on from where it stopped,
with every step it took still in mind, instead of starting over."""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass

import httpx
import pytest
from fastapi import FastAPI
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import ToolMessage

from tests.conftest import TEST_SETTINGS, FakeProviders, api_client, sign_up
from tests.tools.test_on_demand_tools import PlannedModel

STEPS = 2  # each stretch of a run: two model calls


@dataclass
class World:
    app: FastAPI
    client: httpx.AsyncClient
    model: PlannedModel
    org: str
    thread: str

    async def send(self, text: str) -> None:
        response = await self.client.post(f"{self.thread}/messages", json={"text": text})
        assert response.status_code == 201, response.text
        await self.app.state.runs.wait_until_idle()


@pytest.fixture
async def world(providers: FakeProviders) -> AsyncIterator[World]:
    """Ali's bot Sam, whose runs get two model calls a stretch. Runs really run."""
    settings = TEST_SETTINGS.model_copy(update={"run_max_steps": STEPS})
    async with api_client(settings, providers) as (app, client):
        model = PlannedModel()

        async def model_for(_org: uuid.UUID, _model: str, _requester: uuid.UUID | None = None) -> BaseChatModel:
            return model

        app.state.runs.enabled = True
        app.state.runs.model_for = model_for
        me = await sign_up(client)
        org = f"/api/v1/orgs/{me['organizations'][0]['id']}"
        bot = (await client.post(f"{org}/bots", json={"name": "Sam", "securityLevel": "autonomous"})).json()
        thread = (await client.post(f"{org}/threads/dm", json={"botId": bot["id"]})).json()
        yield World(app, client, model, org, f"{org}/threads/{thread['id']}")


async def _stopped_run(world: World) -> str:
    """A run that needs three tool calls, so it stops at its limit of two model calls."""
    world.model.plan = [("demo__current_time", {}), ("demo__current_time", {}), ("demo__current_time", {})]
    await world.send("Check the team three times")
    async with world.app.state.sessionmaker() as db:
        from sqlalchemy import select

        from src.models import Run

        run = (await db.scalars(select(Run).order_by(Run.created_at.desc()))).first()
    assert run is not None
    assert (run.status, run.error_code) == ("failed", "limit"), run.error
    return str(run.id)


async def test_continue_goes_on_from_where_the_run_stopped(world: World) -> None:
    run_id = await _stopped_run(world)
    calls_before = len(world.model.prompts)

    continued = await world.client.post(f"{world.org}/runs/{run_id}/continue")
    assert continued.status_code == 200, continued.text
    assert continued.json()["status"] == "queued"
    await world.app.state.runs.wait_until_idle()

    run = (await world.client.get(f"{world.org}/runs/{run_id}")).json()
    assert run["status"] == "succeeded", run
    # The first call after Continue already held the two tool steps from before: nothing started over.
    first_after = world.model.prompts[calls_before]
    assert sum(isinstance(m, ToolMessage) for m in first_after) == 2
    assert run["maxSteps"] - run["stepsUsed"] >= 0 and run["maxSteps"] > STEPS  # as many steps again


async def test_only_a_run_stopped_at_its_limit_continues_and_only_once(world: World) -> None:
    run_id = await _stopped_run(world)
    first = world.client.post(f"{world.org}/runs/{run_id}/continue")
    assert (await first).status_code == 200
    twice = await world.client.post(f"{world.org}/runs/{run_id}/continue")  # another tab, a moment later
    assert twice.status_code == 200  # it is going again already: nothing changes
    await world.app.state.runs.wait_until_idle()
    assert (await world.client.get(f"{world.org}/runs/{run_id}")).json()["status"] == "succeeded"

    again = await world.client.post(f"{world.org}/runs/{run_id}/continue")  # it finished this time
    assert again.status_code == 409
    assert "stopped at its limit" in again.json()["detail"]


async def test_a_chat_that_moved_on_sends_a_message_instead(world: World) -> None:
    run_id = await _stopped_run(world)
    world.model.plan = []
    await world.send("Never mind, hello")

    refused = await world.client.post(f"{world.org}/runs/{run_id}/continue")
    assert refused.status_code == 409
    assert "moved on" in refused.json()["detail"]
    assert refused.json()["code"] == "send_instead"  # the web sends a message instead


async def test_another_organization_cannot_continue_a_run(world: World) -> None:
    run_id = await _stopped_run(world)
    world.client.cookies.clear()
    other = await sign_up(world.client, name="Bea", email="bea@other.dev")
    other_org = f"/api/v1/orgs/{other['organizations'][0]['id']}"
    assert (await world.client.post(f"{other_org}/runs/{run_id}/continue")).status_code == 404


async def test_continue_gives_the_bots_own_steps_again(world: World) -> None:
    bot = (await world.client.get(f"{world.org}/bots")).json()[0]
    assert (await world.client.patch(f"{world.org}/bots/{bot['id']}", json={"maxSteps": 3})).status_code == 200
    world.model.plan = [("demo__current_time", {})] * 4  # one more than its three steps
    await world.send("Check the team four times")
    async with world.app.state.sessionmaker() as db:
        from sqlalchemy import select

        from src.models import Run

        run = (await db.scalars(select(Run).order_by(Run.created_at.desc()))).first()
    assert run is not None and (run.max_steps, run.error_code) == (3, "limit")
    used = run.steps_used

    continued = (await world.client.post(f"{world.org}/runs/{run.id}/continue")).json()
    assert continued["maxSteps"] == used + 3
    await world.app.state.runs.wait_until_idle()
    assert (await world.client.get(f"{world.org}/runs/{run.id}")).json()["status"] == "succeeded"
