"""Confirming what a tool call did (ADR 0041 §1), on SQLite: looked up right after the call worked and
saved with it, and never able to change how the call ended or to make it run again."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

import httpx
import pytest
from botdesk_plugin_sdk import Confirmation, NoHttp, PluginManifest, ToolContext, ToolResult, ToolSpec
from botdesk_plugin_sdk.testing import FakeHttp
from pydantic import BaseModel

from src.main import create_app
from src.models import ToolExecution
from src.runtime import confirming, tool_pipeline
from src.runtime.confirming import ReadOnlyHttp
from src.runtime.reporter import RunReporter
from src.runtime.runner import RunManager
from src.runtime.tool_pipeline import ExecuteDeps, ToolCallRequest, ToolOutcome
from src.services.tool_execution_service import RunRef
from tests.conftest import TEST_SETTINGS, sign_up


class PostArgs(BaseModel):
    text: str = "hi"


@dataclass
class Board:
    """An app with a board to post on. `answer` is what looking it up finds."""

    posts: list[str] = field(default_factory=list)
    looked_up: list[ToolResult] = field(default_factory=list)
    answer: Confirmation | Exception | Any = field(default_factory=lambda: Confirmation(True, "It's on the board."))
    slow: bool = False
    fails: bool = False

    async def post(self, args: PostArgs, _ctx: ToolContext) -> ToolResult:
        self.posts.append(args.text)
        if self.fails:
            raise RuntimeError("The board is full.")
        return {"posted": args.text}

    async def confirm(self, _args: PostArgs, result: ToolResult, _ctx: ToolContext) -> Confirmation:
        self.looked_up.append(result)
        if self.slow:
            await asyncio.sleep(5)
        if isinstance(self.answer, Exception):
            raise self.answer
        answer: Confirmation = self.answer
        return answer

    def plugin(self) -> PluginManifest:
        def spec(name: str, **more: Any) -> ToolSpec:
            return ToolSpec(name, name, name, PostArgs, "external-send", self.post, idempotent=True, **more)

        tools = (spec("post", confirm=self.confirm), spec("post_blind"))
        return PluginManifest(id="board", name="Board", version="1", description="test", tools=tools)


@dataclass
class World:
    runs: RunManager
    run: RunRef
    board: Board

    async def call(self, tool: str) -> tuple[ToolOutcome, ToolExecution]:
        """A call the bot may make on its own, run to its end: its outcome and its record."""
        request = ToolCallRequest(f"call-{uuid.uuid4().hex[:6]}", tool, {"text": "Launch at 3 PM"})
        prepared = tool_pipeline.prepare(self.runs.registry, request, level="autonomous", tainted=False)
        async with self.runs.sessionmaker() as db:
            hour = timedelta(hours=1)
            recorded = await tool_pipeline.record(db, self.run, prepared, tainted=False, approval_expiry=hour)
            await db.commit()
        execution_id = recorded.execution.id
        outcome = await tool_pipeline.execute(self.deps(), execution_id)
        again = await tool_pipeline.execute(self.deps(), execution_id)  # a node that starts again
        assert (again.text, again.failed) == (outcome.text, outcome.failed) or outcome.failed
        async with self.runs.sessionmaker() as db:
            row = await db.get(ToolExecution, execution_id)
        assert row is not None
        return outcome, row

    def deps(self) -> ExecuteDeps:
        runs, run = self.runs, self.run
        reporter = RunReporter(runs.sessionmaker, runs.bus, run.org_id, run.thread_id, run.run_id)
        return ExecuteDeps(runs.sessionmaker, runs.registry, reporter, run, timeout_seconds=5)


@pytest.fixture
async def world() -> AsyncIterator[World]:
    app = create_app(TEST_SETTINGS)
    async with app.router.lifespan_context(app):
        app.state.runs.enabled = False
        board = Board()
        app.state.runs.registry.register(board.plugin())
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            org_id = (await sign_up(client))["organizations"][0]["id"]
            org = f"/api/v1/orgs/{org_id}"
            bot = (await client.post(f"{org}/bots", json={"name": "Scout"})).json()
            thread = (await client.post(f"{org}/threads/dm", json={"botId": bot["id"]})).json()
            sent = (await client.post(f"{org}/threads/{thread['id']}/messages", json={"text": "Hi"})).json()
            ids = (sent["runIds"][0], org_id, thread["id"], bot["id"])
            yield World(app.state.runs, RunRef(*(uuid.UUID(value) for value in ids)), board)


async def test_a_call_that_worked_is_looked_up_and_what_was_found_is_saved(world: World) -> None:
    link = "https://board.example.com/posts/1"
    world.board.answer = Confirmation(True, "BotDesk found it\n on the board.", link)
    outcome, row = await world.call("board.post")
    assert not outcome.failed
    assert row.confirmation == {"state": "confirmed", "detail": "BotDesk found it on the board.", "link": link}
    assert world.board.looked_up == [{"posted": "Launch at 3 PM"}]


async def test_not_being_there_never_fails_the_call_or_runs_it_again(world: World) -> None:
    world.board.answer = Confirmation(False, "It isn't on the board.")
    outcome, row = await world.call("board.post")
    assert (outcome.failed, row.status) == (False, "succeeded")
    assert "isn't on the board" not in outcome.text  # the call's answer is what the tool said
    assert row.confirmation == {"state": "not_confirmed", "detail": "It isn't on the board.", "link": None}
    assert world.board.posts == ["Launch at 3 PM"]


@pytest.mark.parametrize("answer", [RuntimeError("The board is down."), TimeoutError(), "yes"])
async def test_a_look_that_fails_says_it_couldnt_look(world: World, answer: Any) -> None:
    world.board.answer = answer
    outcome, row = await world.call("board.post")
    assert (outcome.failed, row.status) == (False, "succeeded")
    assert row.confirmation is not None and row.confirmation["state"] == "unknown"
    assert "board is down" not in row.confirmation["detail"]  # the other app's words stay out


async def test_a_slow_look_is_given_up_on(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(confirming.confirm_call, "__kwdefaults__", {"seconds": 0.05})
    world.board.slow = True
    outcome, row = await world.call("board.post")
    assert not outcome.failed
    assert row.confirmation == {"state": "unknown", "detail": confirming.TOO_SLOW, "link": None}


async def test_a_call_that_failed_or_cant_be_checked_has_nothing_to_confirm(world: World) -> None:
    _, blind = await world.call("board.post_blind")
    assert (blind.status, blind.confirmation) == ("succeeded", None)
    world.board.fails = True
    _, failed = await world.call("board.post")
    assert (failed.status, failed.confirmation) == ("failed", None)
    assert world.board.looked_up == []


async def test_a_plugin_cant_put_a_script_link_in_a_receipt(world: World) -> None:
    for link in ("javascript:alert(1)", "http://board.example.com/1", "https://", "https://[bad"):
        world.board.answer = Confirmation(True, "It's on the board.", link)
        _, row = await world.call("board.post")
        assert row.confirmation is not None and row.confirmation["link"] is None


async def test_a_confirmation_may_only_read() -> None:
    http = FakeHttp(["api.example.com"])
    http.route("GET", "https://api.example.com/posts/1", json={"id": 1})
    looking = ReadOnlyHttp(http)
    assert (await looking.request("get", "https://api.example.com/posts/1")).json() == {"id": 1}
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        with pytest.raises(Exception, match="may only read"):
            await looking.request(method, "https://api.example.com/posts/1")
    with pytest.raises(Exception, match="no web access"):
        await ReadOnlyHttp(NoHttp()).request("GET", "https://api.example.com/posts/1")
