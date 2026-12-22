"""Try again (a run that failed or was stopped before it answered), in real runs on SQLite: the same message is
answered, nothing the run already did is done twice, and a chat opened later still says it wasn't answered."""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage
from pydantic import Field
from sqlalchemy import select, update

from src.core.database import utcnow
from src.models import Run, ToolExecution
from tests.conftest import TEST_SETTINGS, FakeProviders, api_client, sign_up
from tests.support.models import PlannedModel


class BreakingModel(PlannedModel):
    """Breaks on its call number `breaks_at` (counting from 0), once."""

    breaks_at: list[int] = Field(default_factory=list)

    def _respond(self, messages: list[BaseMessage]) -> tuple[str, dict[str, Any] | None]:
        if len(self.prompts) in self.breaks_at:
            self.breaks_at.clear()
            raise RuntimeError("The provider went away.")
        return super()._respond(messages)


@dataclass
class World:
    app: FastAPI
    client: httpx.AsyncClient
    model: BreakingModel
    org: str
    thread: str
    bot: str

    async def send(self, text: str) -> str:
        """Send a message and let its run end. Returns the run's id."""
        response = await self.client.post(f"{self.thread}/messages", json={"text": text})
        assert response.status_code == 201, response.text
        await self.app.state.runs.wait_until_idle()
        (run_id,) = response.json()["runIds"]
        return str(run_id)

    async def run(self, run_id: str) -> dict[str, Any]:
        found: dict[str, Any] = (await self.client.get(f"{self.org}/runs/{run_id}")).json()
        return found

    async def retry(self, run_id: str) -> httpx.Response:
        return await self.client.post(f"{self.org}/runs/{run_id}/retry")

    async def unanswered(self) -> list[dict[str, Any]]:
        listed: list[dict[str, Any]] = (await self.client.get(f"{self.thread}/runs?active=true")).json()["unanswered"]
        return listed

    async def texts(self) -> list[str]:
        messages = (await self.client.get(f"{self.thread}/messages")).json()
        return [p["text"] for m in messages for p in m["parts"] if p["type"] == "text"]


@pytest.fixture
async def world(providers: FakeProviders) -> AsyncIterator[World]:
    async with api_client(TEST_SETTINGS, providers) as (app, client):
        model = BreakingModel()

        async def model_for(_org: uuid.UUID, _model: str, _requester: uuid.UUID | None = None) -> BaseChatModel:
            return model

        app.state.runs.enabled = True
        app.state.runs.model_for = model_for
        me = await sign_up(client)
        org = f"/api/v1/orgs/{me['organizations'][0]['id']}"
        bot = (await client.post(f"{org}/bots", json={"name": "Sam", "securityLevel": "autonomous"})).json()
        thread = (await client.post(f"{org}/threads/dm", json={"botId": bot["id"]})).json()
        yield World(app, client, model, org, f"{org}/threads/{thread['id']}", bot["id"])


async def test_a_failed_reply_is_still_there_when_the_chat_is_opened_later(world: World) -> None:
    world.model.breaks_at = [0]
    run_id = await world.send("What time is it?")

    (failed,) = await world.unanswered()
    assert (failed["id"], failed["status"], failed["errorCode"]) == (run_id, "failed", None)
    assert failed["error"] and failed["triggerMessageId"] and failed["finishedAt"]


async def test_try_again_answers_the_same_message(world: World) -> None:
    world.model.breaks_at = [0]
    run_id = await world.send("What time is it?")

    again = await world.retry(run_id)
    assert again.status_code == 200, again.text
    assert again.json()["status"] == "queued"
    await world.app.state.runs.wait_until_idle()

    assert (await world.run(again.json()["id"]))["status"] == "succeeded"
    assert await world.texts() == ["What time is it?", "Done."]  # the message isn't sent twice
    assert await world.unanswered() == []


async def test_try_again_keeps_the_steps_already_taken(world: World) -> None:
    world.model.plan = [("demo__current_time", {}), ("demo__current_time", {})]
    world.model.breaks_at = [2]  # after both tools ran
    run_id = await world.send("Check the time twice")
    assert (await world.run(run_id))["status"] == "failed"

    assert (await world.retry(run_id)).json()["id"] == run_id
    await world.app.state.runs.wait_until_idle()

    assert (await world.run(run_id))["status"] == "succeeded"
    async with world.app.state.sessionmaker() as db:
        assert len(list(await db.scalars(select(ToolExecution)))) == 2  # neither ran again


async def test_pressing_twice_starts_it_once(world: World) -> None:
    world.model.breaks_at = [0]
    run_id = await world.send("What time is it?")
    first, second = await world.retry(run_id), await world.retry(run_id)
    assert (first.status_code, second.status_code) == (200, 200)
    await world.app.state.runs.wait_until_idle()

    assert await world.texts() == ["What time is it?", "Done."]
    answered = await world.retry(run_id)
    assert answered.status_code == 409
    assert "answered" in answered.json()["detail"]


async def test_a_stopped_run_starts_afresh(world: World) -> None:
    run_id = await world.send("What time is it?")
    async with world.app.state.sessionmaker() as db:  # as if Stop was pressed before its answer was saved
        await db.execute(
            update(Run)
            .where(Run.id == uuid.UUID(run_id))
            .values(status="cancelled", reply_message_id=None, finished_at=utcnow())
        )
        await db.commit()
    (stopped,) = await world.unanswered()
    assert (stopped["id"], stopped["status"]) == (run_id, "cancelled")

    again = (await world.retry(run_id)).json()
    assert again["id"] != run_id
    assert again["triggerMessageId"] == stopped["triggerMessageId"]
    assert (await world.retry(run_id)).json()["id"] == again["id"]  # pressed twice: the same new run
    await world.app.state.runs.wait_until_idle()
    assert (await world.run(again["id"]))["status"] == "succeeded"
    assert await world.unanswered() == []


async def test_a_message_stopped_before_it_started_is_not_listed(world: World) -> None:
    run_id = await world.send("What time is it?")
    async with world.app.state.sessionmaker() as db:
        await db.execute(
            update(Run)
            .where(Run.id == uuid.UUID(run_id))
            .values(status="cancelled", reply_message_id=None, started_at=None)
        )
        await db.commit()
    assert await world.unanswered() == []


async def test_a_chat_that_moved_on_sends_the_message_again_instead(world: World) -> None:
    world.model.breaks_at = [0]
    run_id = await world.send("What time is it?")
    await world.send("Never mind, hello")

    refused = await world.retry(run_id)
    assert refused.status_code == 409
    assert refused.json()["code"] == "send_instead"
    assert [r["id"] for r in await world.unanswered()] == [run_id]  # still said, where it happened


async def test_another_bot_answering_the_same_message_does_not_get_in_the_way(world: World) -> None:
    kit = (await world.client.post(f"{world.org}/bots", json={"name": "Kit"})).json()
    group = await world.client.post(
        f"{world.org}/threads/groups", json={"title": "Both", "botIds": [world.bot, kit["id"]]}
    )
    world.thread = f"{world.org}/threads/{group.json()['id']}"
    world.model.breaks_at = [0]
    sent = await world.client.post(f"{world.thread}/messages", json={"text": "@sam and @kit, what time is it?"})
    await world.app.state.runs.wait_until_idle()
    first, _ = sent.json()["runIds"]
    assert (await world.run(first))["status"] == "failed"

    assert (await world.retry(first)).status_code == 200
    await world.app.state.runs.wait_until_idle()
    assert (await world.texts()).count("Done.") == 2


async def test_another_organization_cannot_try_a_run_again(world: World) -> None:
    world.model.breaks_at = [0]
    run_id = await world.send("What time is it?")
    world.client.cookies.clear()
    other = await sign_up(world.client, name="Bea", email="bea@other.dev")
    other_org = f"/api/v1/orgs/{other['organizations'][0]['id']}"
    assert (await world.client.post(f"{other_org}/runs/{run_id}/retry")).status_code == 404
