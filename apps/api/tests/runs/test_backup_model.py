"""A bot's backup model, in real runs on SQLite: when its model's provider is down, busy or over a limit
before the reply starts, the run goes on with the backup, for the rest of the run. Errors about the
request itself, a reply already under way, or no backup: the run fails as before."""

import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage
from langchain_core.outputs import ChatGenerationChunk
from sqlalchemy import select, update

from src.models import Bot, Run
from src.runtime.chat_model import ModelPrice, ModelUnavailable, provider_unavailable
from tests.conftest import TEST_SETTINGS, FakeProviders, api_client, sign_up
from tests.tools.test_on_demand_tools import PlannedModel

MAIN = "anthropic:claude-main"
BACKUP = "openai:gpt-backup"


class ProviderError(Exception):
    """What a provider SDK raises: an error with the HTTP status."""

    def __init__(self, status_code: int) -> None:
        super().__init__(f"Error code: {status_code}")
        self.status_code = status_code


class FailingModel(PlannedModel):
    """Fails every call with `error`, after streaming `before` (words of a reply already under way)."""

    error: Exception = ProviderError(529)
    before: str = ""

    def _chunks(self, messages: list[BaseMessage]) -> Iterator[ChatGenerationChunk]:
        from langchain_core.messages import AIMessageChunk

        self.prompts.append(messages)
        if self.before:
            yield ChatGenerationChunk(message=AIMessageChunk(content=self.before))
        raise self.error


@dataclass
class World:
    app: FastAPI
    client: httpx.AsyncClient
    org: str
    bot_id: str
    thread: str
    main: FailingModel
    backup: PlannedModel
    asked_for: list[str] = field(default_factory=list)

    async def send(self, text: str) -> list[dict[str, Any]]:
        response = await self.client.post(f"{self.thread}/messages", json={"text": text})
        assert response.status_code == 201, response.text
        await self.app.state.runs.wait_until_idle()
        listed = (await self.client.get(f"{self.thread}/messages")).json()
        return listed if isinstance(listed, list) else listed["items"]

    async def failed_with(self) -> str | None:
        """The newest run's error when it failed (a failed run saves no reply), else None."""
        async with self.app.state.sessionmaker() as db:
            run = (await db.scalars(select(Run).order_by(Run.created_at.desc()))).first()
        assert run is not None
        return run.error if run.status == "failed" else None

    async def models(self, *, model_id: str = MAIN, backup: str = BACKUP) -> None:
        async with self.app.state.sessionmaker() as db:
            await db.execute(
                update(Bot).where(Bot.id == uuid.UUID(self.bot_id)).values(model_id=model_id, backup_model_id=backup)
            )
            await db.commit()


@pytest.fixture
async def world(providers: FakeProviders) -> AsyncIterator[World]:
    """Ali's bot Sam, whose model fails as each test says; its backup answers. Runs really run."""
    async with api_client(TEST_SETTINGS, providers) as (app, client):
        main, backup = FailingModel(), PlannedModel()
        asked_for: list[str] = []

        async def model_for(_org: uuid.UUID, model_id: str, _requester: uuid.UUID | None = None) -> BaseChatModel:
            asked_for.append(model_id)
            return backup if model_id == BACKUP else main

        async def price_for(_org: uuid.UUID, model_id: str, _requester: uuid.UUID | None = None) -> ModelPrice:
            return ModelPrice(model_id=model_id, provider=model_id.partition(":")[0], pricing=None)

        app.state.runs.enabled = True
        app.state.runs.model_for = model_for
        app.state.runs.price_for = price_for
        me = await sign_up(client)
        org = f"/api/v1/orgs/{me['organizations'][0]['id']}"
        bot = (await client.post(f"{org}/bots", json={"name": "Sam", "securityLevel": "autonomous"})).json()
        thread = (await client.post(f"{org}/threads/dm", json={"botId": bot["id"]})).json()
        world = World(app, client, org, bot["id"], f"{org}/threads/{thread['id']}", main, backup, asked_for)
        await world.models()
        yield world


def _reply(items: list[dict[str, Any]]) -> dict[str, Any]:
    return next(m for m in reversed(items) if m["author"]["type"] == "bot")


@pytest.mark.parametrize(
    "error", [ProviderError(529), ProviderError(429), ProviderError(503), ProviderError(401), ModelUnavailable("gone")]
)
async def test_a_provider_that_cant_serve_hands_the_run_to_the_backup(world: World, error: Exception) -> None:
    world.main.error = error
    reply = _reply(await world.send("Hello"))
    assert reply["status"] != "error", reply
    assert "Done." in str(reply["parts"])
    assert world.asked_for[:2] == [MAIN, BACKUP]


async def test_after_switching_the_rest_of_the_run_stays_on_the_backup(world: World) -> None:
    """Each step would otherwise wait out the provider's own retries again."""
    world.backup.plan = [("demo__current_time", {}), ("demo__current_time", {})]
    await world.send("Who is on the team?")
    assert len(world.main.prompts) == 1  # tried once
    assert len(world.backup.prompts) == 3  # every step after
    assert await world.failed_with() is None


@pytest.mark.parametrize("error", [ProviderError(400), ProviderError(413), ValueError("the prompt is too long")])
async def test_an_error_about_the_request_fails_the_run_as_before(world: World, error: Exception) -> None:
    world.main.error = error
    await world.send("Hello")
    assert await world.failed_with()
    assert world.backup.prompts == []


async def test_a_reply_already_under_way_is_never_written_twice(world: World) -> None:
    world.main.before = "Sure, here"
    world.main.error = ProviderError(503)
    await world.send("Hello")
    assert await world.failed_with()
    assert world.backup.prompts == []


async def test_without_a_backup_the_run_fails_as_before(world: World) -> None:
    await world.models(backup="")
    await world.send("Hello")
    assert "problem on its side" in (await world.failed_with() or "")


async def test_a_backup_needs_a_connected_provider(world: World) -> None:
    changed = await world.client.patch(f"{world.org}/bots/{world.bot_id}", json={"backupModelId": "groq:llama-3.3-70b"})
    assert changed.status_code == 400
    assert "isn't connected" in changed.json()["detail"]
    cleared = await world.client.patch(f"{world.org}/bots/{world.bot_id}", json={"backupModelId": ""})
    assert cleared.status_code == 200
    assert cleared.json()["backupModelId"] == ""


def test_what_counts_as_the_provider_being_unavailable() -> None:
    wrapped = RuntimeError("langchain")
    wrapped.__cause__ = ProviderError(529)
    assert provider_unavailable(wrapped)
    assert provider_unavailable(httpx.ConnectError("refused"))
    assert provider_unavailable(httpx.ReadTimeout("slow"))
    assert not provider_unavailable(ProviderError(400))
    assert not provider_unavailable(ValueError("maximum context length"))
