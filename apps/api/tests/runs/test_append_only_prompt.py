"""A run only ever adds to its prompt (`runtime/prompt.py`), in real runs on SQLite against a fake Anthropic API:
what one step sent, the next begins with, byte for byte. Providers' prompt caches need that, and so does what
Claude thought before a tool call, which it refuses to read again after a different start."""

import json
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import timedelta
from itertools import pairwise
from typing import Any

import httpx
import httpx2
import pytest
from fastapi import FastAPI
from langchain_core.language_models import BaseChatModel

from src.core.database import utcnow
from src.runtime.graph import model_step
from tests.conftest import TEST_SETTINGS, FakeProviders, api_client, sign_up
from tests.support.anthropic_fake import claude_stream, claude_with, sent_body

LOOK: tuple[str, dict[str, Any]] = ("demo__current_time", {})
MARK = "cache_control"


@dataclass
class Desk:
    """Ali's chat with his bot Sam, on a Claude that makes the tool calls in `plan`, then answers."""

    app: FastAPI
    client: httpx.AsyncClient
    chat: str
    plan: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    sent: list[dict[str, Any]] = field(default_factory=list)
    before_each: Any = None  # called with the number of the request, before it's answered

    def anthropic_api(self, request: httpx2.Request) -> httpx2.Response:
        self.sent.append(sent_body(request))
        if self.before_each:
            self.before_each(len(self.sent))
        return claude_stream("Looking.", call=self.plan.pop(0)) if self.plan else claude_stream("Done.")

    async def send(self, text: str, *plan: tuple[str, dict[str, Any]]) -> list[dict[str, Any]]:
        """The requests of the run this message started."""
        self.plan = list(plan)
        already = len(self.sent)
        response = await self.client.post(f"{self.chat}/messages", json={"text": text})
        assert response.status_code == 201, response.text
        await self.app.state.runs.wait_until_idle()
        return self.sent[already:]


@pytest.fixture
async def desk(providers: FakeProviders) -> AsyncIterator[Desk]:
    async with api_client(TEST_SETTINGS, providers) as (app, client):
        me = await sign_up(client)
        org = f"/api/v1/orgs/{me['organizations'][0]['id']}"
        new = {"name": "Sam", "securityLevel": "autonomous", "instructions": "Be kind."}
        bot = (await client.post(f"{org}/bots", json=new)).json()
        thread = (await client.post(f"{org}/threads/dm", json={"botId": bot["id"]})).json()
        desk = Desk(app, client, f"{org}/threads/{thread['id']}")
        claude = claude_with(desk.anthropic_api, "claude-sonnet-5-6")

        async def model_for(_org: uuid.UUID, _model: str, _requester: uuid.UUID | None = None) -> BaseChatModel:
            return claude

        app.state.runs.enabled = True
        app.state.runs.model_for = model_for
        yield desk


def _unmarked(value: Any) -> Any:
    """Without the cache marks: they may move, and aren't part of what a provider compares."""
    if isinstance(value, dict):
        return {key: _unmarked(part) for key, part in value.items() if key != MARK}
    return [_unmarked(part) for part in value] if isinstance(value, list) else value


def _pieces(body: dict[str, Any]) -> list[str]:
    """The prompt in the order Anthropic reads it, one piece for each tool and content block."""
    pieces = [*body["tools"], *body["system"]]
    for message in body["messages"]:
        content = message["content"]
        blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content
        pieces += [{"role": message["role"], **block} for block in blocks]
    return [json.dumps(_unmarked(piece)) for piece in pieces]


def _begins_with(later: dict[str, Any], earlier: dict[str, Any]) -> bool:
    start = _pieces(earlier)
    return _pieces(later)[: len(start)] == start


async def test_every_step_begins_with_exactly_what_the_step_before_sent(desk: Desk) -> None:
    await desk.send("Hello")
    steps = await desk.send("What time is it?", LOOK, ("team__list_bots", {}), LOOK)

    assert len(steps) == 4
    for earlier, later in pairwise(steps):
        assert _begins_with(later, earlier)
        assert len(_pieces(later)) > len(_pieces(earlier))
    assert '"signature": "c2Vh"' in json.dumps(steps[-1])  # and what it thought is still there


async def test_a_long_wait_adds_the_new_time_and_changes_nothing_before_it(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    start = utcnow()
    now = [start]
    monkeypatch.setattr(model_step, "utcnow", lambda: now[0])

    def later(request: int) -> None:
        now[0] = start + timedelta(minutes=request * 4)

    desk.before_each = later
    steps = await desk.send("What time is it?", LOOK, LOOK, LOOK)

    assert all(_begins_with(after, before) for before, after in pairwise(steps))
    assert [json.dumps(step).count("[BotDesk] It's now") for step in steps] == [0, 0, 1, 1]  # 0, 4, 8, 12 minutes
    assert f"{start + timedelta(minutes=8):%H:%M} in UTC" in _pieces(steps[2])[-1]


async def test_the_next_message_begins_with_the_instructions_and_the_chat_so_far(desk: Desk) -> None:
    await desk.send("Hello")
    (first,) = await desk.send("My name is Ali")
    (second,) = await desk.send("Who am I?")

    assert second["tools"] == first["tools"] and second["system"] == first["system"]
    # Up to the mark of the first: only the time and the message after it are new to the second.
    kept = [i for i, block in enumerate(_blocks(first)) if MARK in block]
    assert len(kept) == 1
    assert [_unmarked(b) for b in _blocks(second)[: kept[0] + 1]] == [
        _unmarked(b) for b in _blocks(first)[: kept[0] + 1]
    ]
    assert "Today is" in json.dumps(_blocks(first)[kept[0] + 1])
    assert "Today is" not in json.dumps(first["system"])


def _blocks(body: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        block
        for message in body["messages"]
        for block in (
            [{"type": "text", "text": message["content"]}]
            if isinstance(message["content"], str)
            else message["content"]
        )
    ]


async def test_never_more_marks_than_anthropic_takes(desk: Desk) -> None:
    for number in range(4):
        steps = await desk.send(f"Look {number}", LOOK)
    for step in steps:
        assert json.dumps(step).count(f'"{MARK}"') <= 4
        assert step[MARK] == {"type": "ephemeral"}
