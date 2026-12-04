"""A request too big for the model, in real runs on SQLite. Groq's free tier refuses any request bigger
than its per-minute token limit (413 "Request too large"), and every model refuses a prompt longer than
it reads (`ContextOverflowError`). Waiting doesn't help either: the run's model call is sent once more
with what the run read cut much shorter, and fails as before only if that is still too big."""

import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from typing import Any

import httpx
import httpx2
import openai
import pytest
from botdesk_plugin_sdk import NoArgs, PluginManifest, ToolContext, ToolSpec
from fastapi import FastAPI
from langchain_core.exceptions import ContextOverflowError
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage, ToolMessage
from langchain_core.outputs import ChatGenerationChunk
from sqlalchemy import select

from src.models import Run
from src.runtime.chat_model import ModelPrice, request_too_big
from tests.conftest import TEST_SETTINGS, FakeProviders, api_client, sign_up
from tests.tools.test_on_demand_tools import PlannedModel

PAGE = "A long page about the team plan. " * 600  # about 20,000 characters


async def _read_page(_args: NoArgs, _ctx: ToolContext) -> dict[str, Any]:
    return {"text": PAGE}


WIKI = PluginManifest(
    id="wiki",
    name="Wiki",
    version="1",
    description="The team's wiki.",
    tools=(
        ToolSpec(
            name="read_page",
            title="Read page",
            description="Read a wiki page.",
            args_model=NoArgs,
            risk="read",
            handler=_read_page,
        ),
    ),
)


def groq_too_large() -> openai.APIStatusError:
    """What the OpenAI SDK raises when Groq refuses a request bigger than its per-minute token limit."""
    body = {
        "message": "Request too large for model `openai/gpt-oss-120b` in organization `org_test` service tier "
        "`on_demand` on tokens per minute (TPM): Limit 8000, Requested 9512, please reduce your message size "
        "and try again.",
        "type": "tokens",
        "code": "rate_limit_exceeded",
    }
    request = httpx2.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    return openai.APIStatusError(f"Error code: 413 - {body}", response=httpx2.Response(413, request=request), body=body)


def context_overflow() -> ContextOverflowError:
    return ContextOverflowError("prompt is too long: 210000 tokens > 200000 maximum")


def _read(messages: list[BaseMessage]) -> int:
    """The characters of tool results in a prompt: what grows as a run reads."""
    return sum(len(str(m.content)) for m in messages if isinstance(m, ToolMessage))


class TooBigModel(PlannedModel):
    """Refuses every call whose tool results add up to more than `limit` characters (with Groq's 413,
    or a context overflow when `overflow`), then works through its plan as usual."""

    limit: int = 8_000
    overflow: bool = False
    refused: int = 0

    def _chunks(self, messages: list[BaseMessage]) -> Iterator[ChatGenerationChunk]:
        if _read(messages) > self.limit:
            self.prompts.append(messages)
            self.refused += 1
            raise context_overflow() if self.overflow else groq_too_large()
        yield from super()._chunks(messages)


@dataclass
class World:
    app: FastAPI
    client: httpx.AsyncClient
    thread: str
    model: TooBigModel

    async def send(self, text: str) -> list[dict[str, Any]]:
        response = await self.client.post(f"{self.thread}/messages", json={"text": text})
        assert response.status_code == 201, response.text
        await self.app.state.runs.wait_until_idle()
        listed = (await self.client.get(f"{self.thread}/messages")).json()
        return listed if isinstance(listed, list) else listed["items"]

    async def failed_with(self) -> str | None:
        """The newest run's error when it failed, else None."""
        async with self.app.state.sessionmaker() as db:
            run = (await db.scalars(select(Run).order_by(Run.created_at.desc()))).first()
        assert run is not None
        return run.error if run.status == "failed" else None


@pytest.fixture
async def world(providers: FakeProviders) -> AsyncIterator[World]:
    """Ali's bot Sam reads two long wiki pages on a model that takes little at once. Runs really run."""
    async with api_client(TEST_SETTINGS, providers) as (app, client):
        model = TooBigModel(plan=[("wiki__read_page", {}), ("wiki__read_page", {})])

        async def model_for(_org: uuid.UUID, _model_id: str, _requester: uuid.UUID | None = None) -> BaseChatModel:
            return model

        async def price_for(_org: uuid.UUID, model_id: str, _requester: uuid.UUID | None = None) -> ModelPrice:
            return ModelPrice(model_id=model_id, provider="groq", pricing=None)

        app.state.runs.enabled = True
        app.state.runs.model_for = model_for
        app.state.runs.price_for = price_for
        app.state.runs.registry.register(WIKI)
        me = await sign_up(client)
        org = f"/api/v1/orgs/{me['organizations'][0]['id']}"
        bot = (await client.post(f"{org}/bots", json={"name": "Sam", "securityLevel": "autonomous"})).json()
        thread = (await client.post(f"{org}/threads/dm", json={"botId": bot["id"]})).json()
        yield World(app, client, f"{org}/threads/{thread['id']}", model)


@pytest.mark.parametrize("overflow", [False, True], ids=["groq-413", "context-overflow"])
async def test_a_request_too_big_is_sent_again_with_what_the_run_read_cut_short(world: World, overflow: bool) -> None:
    world.model.overflow = overflow
    items = await world.send("What does the team plan cost? Check both pages.")

    assert await world.failed_with() is None
    reply = next(m for m in reversed(items) if m["author"]["type"] == "bot")
    assert "Done." in str(reply["parts"])
    assert world.model.refused == 2  # once after each page, each time sent again shorter
    answered = [p for p in world.model.prompts if _read(p) <= world.model.limit]
    assert len(answered) == 3  # the first step, then each step that was cut
    cut = answered[-1]
    assert "more characters cut" in str(cut[-1].content)  # even the latest page, as a last resort
    # The run keeps what it read: the pages are saved whole.
    assert sum(PAGE[:200] in str(m) for m in world.model.prompts[-2]) == 2


async def test_still_too_big_after_cutting_fails_as_before(world: World) -> None:
    world.model.limit = 100
    await world.send("What does the team plan cost?")

    assert world.model.refused == 2  # the call and one try with less: no more
    assert "too big for the model" in (await world.failed_with() or "")


def test_what_counts_as_too_big() -> None:
    assert request_too_big(groq_too_large())
    assert request_too_big(context_overflow())
    wrapped = RuntimeError("langchain")
    wrapped.__cause__ = groq_too_large()
    assert request_too_big(wrapped)
    assert request_too_big(ValueError("This model's maximum context length is 128000 tokens"))

    request = httpx2.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    rate_limited = openai.RateLimitError(
        "Error code: 429", response=httpx2.Response(429, request=request), body={"code": "rate_limit_exceeded"}
    )
    assert not request_too_big(rate_limited)
    assert not request_too_big(ValueError("tools: maximum number of items is 128"))
