"""A tool call the provider refuses, in real runs on SQLite. Groq checks every tool call against the
tool's schema and refuses a bad one in the middle of the stream (through the OpenAI SDK: an `APIError`
with code "tool_use_failed"). The model is told why and tries again, twice at most, as long as none of
its reply has reached the chat; then the run fails, saying what went wrong."""

import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from typing import Any

import httpx
import httpx2
import openai
import pytest
from fastapi import FastAPI
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessageChunk, BaseMessage, HumanMessage
from langchain_core.outputs import ChatGenerationChunk
from sqlalchemy import select

from src.models import Run
from src.runtime.chat_model import ModelPrice, refused_tool_call
from tests.conftest import TEST_SETTINGS, FakeProviders, api_client, sign_up
from tests.tools.test_on_demand_tools import PlannedModel

GROQ = "https://api.groq.com/openai/v1/chat/completions"
REASON = (
    "tool call validation failed: parameters for tool browser__search did not match schema: "
    "errors: [`/ref`: minimum: got 0, want 1]"
)


def groq_refusal() -> openai.APIError:
    """What the OpenAI SDK raises when Groq's stream ends with its "tool_use_failed" error."""
    body = {
        "message": f"Tool call validation failed: {REASON}",
        "type": "invalid_request_error",
        "code": "tool_use_failed",
        "failed_generation": '{"name": "browser__search", "arguments": {"ref": 0, "text": "team plan"}}',
    }
    return openai.APIError(body["message"], httpx2.Request("POST", GROQ), body=body)


class RefusingModel(PlannedModel):
    """Its first `refusals` calls are refused by the provider, after streaming `before`; then it
    works through its plan as usual."""

    refusals: int = 1
    before: str = ""

    def _chunks(self, messages: list[BaseMessage]) -> Iterator[ChatGenerationChunk]:
        if self.refusals <= 0:
            yield from super()._chunks(messages)
            return
        self.refusals -= 1
        self.prompts.append(messages)
        if self.before:
            yield ChatGenerationChunk(message=AIMessageChunk(content=self.before))
        raise groq_refusal()


@dataclass
class World:
    app: FastAPI
    client: httpx.AsyncClient
    thread: str
    model: RefusingModel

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
    """Ali's bot Sam on a Groq model whose tool calls get refused as each test says. Runs really run."""
    async with api_client(TEST_SETTINGS, providers) as (app, client):
        model = RefusingModel(plan=[("demo__current_time", {})])

        async def model_for(_org: uuid.UUID, _model_id: str, _requester: uuid.UUID | None = None) -> BaseChatModel:
            return model

        async def price_for(_org: uuid.UUID, model_id: str, _requester: uuid.UUID | None = None) -> ModelPrice:
            return ModelPrice(model_id=model_id, provider="groq", pricing=None)

        app.state.runs.enabled = True
        app.state.runs.model_for = model_for
        app.state.runs.price_for = price_for
        me = await sign_up(client)
        org = f"/api/v1/orgs/{me['organizations'][0]['id']}"
        bot = (await client.post(f"{org}/bots", json={"name": "Sam", "securityLevel": "autonomous"})).json()
        thread = (await client.post(f"{org}/threads/dm", json={"botId": bot["id"]})).json()
        yield World(app, client, f"{org}/threads/{thread['id']}", model)


def _reply(items: list[dict[str, Any]]) -> dict[str, Any]:
    return next(m for m in reversed(items) if m["author"]["type"] == "bot")


async def test_a_refused_tool_call_is_tried_again_with_the_providers_reason(world: World) -> None:
    items = await world.send("What time is it?")

    assert await world.failed_with() is None
    reply = _reply(items)
    assert "Done." in str(reply["parts"])
    assert {"tool": "demo.current_time", "status": "succeeded"}.items() <= reply["parts"][0].items()
    refused, retried = world.model.prompts[0], world.model.prompts[1]
    note = retried[-1]
    assert isinstance(note, HumanMessage)
    assert note.text.startswith("[BotDesk]") and REASON in note.text
    assert retried[:-1] == refused  # the same call, with the reason added
    # The note was for that one call: later steps don't carry it, and the chat never shows it.
    assert all("[BotDesk]" not in m.text for m in world.model.prompts[-1])
    assert "[BotDesk]" not in str(items)


async def test_a_model_that_keeps_calling_tools_wrong_fails_after_two_retries(world: World) -> None:
    world.model.refusals = 99
    await world.send("What time is it?")

    assert len(world.model.prompts) == 3  # the call and two retries
    error = await world.failed_with() or ""
    assert "called a tool the wrong way" in error
    assert "minimum: got 0, want 1" in error


async def test_a_reply_already_under_way_is_never_retried(world: World) -> None:
    """Asking again would write the start of the reply twice."""
    world.model.before = "Let me check"
    await world.send("What time is it?")

    assert len(world.model.prompts) == 1
    assert await world.failed_with()


def test_what_counts_as_a_refused_tool_call() -> None:
    assert refused_tool_call(groq_refusal()) == f"Tool call validation failed: {REASON}"
    # Not streamed: the SDK's 400 carries the same error body.
    request = httpx2.Request("POST", GROQ)
    function_failed = {"message": "Failed to call a function. Please adjust your prompt.", "code": "tool_use_failed"}
    bad_request = openai.BadRequestError(
        "Error code: 400", response=httpx2.Response(400, request=request), body=function_failed
    )
    assert refused_tool_call(bad_request) == function_failed["message"]
    wrapped = RuntimeError("langchain")
    wrapped.__cause__ = groq_refusal()
    assert refused_tool_call(wrapped)

    other_400 = openai.BadRequestError(
        "Error code: 400",
        response=httpx2.Response(400, request=request),
        body={"message": "messages: must not be empty", "code": "invalid_request"},
    )
    assert refused_tool_call(other_400) is None
    assert refused_tool_call(ValueError("the prompt is too long")) is None
