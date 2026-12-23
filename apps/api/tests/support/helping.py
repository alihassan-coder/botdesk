"""A bot with helpers, for tests (ADR 0047): a model that plays the bot and each of its helpers by a script,
and a pretend web that records what was read."""

import asyncio
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

from botdesk_plugin_sdk import NotDone, ToolContext, ToolResult
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessageChunk, BaseMessage, HumanMessage, SystemMessage
from langchain_core.messages.ai import UsageMetadata
from langchain_core.outputs import ChatGenerationChunk, ChatResult
from pydantic import Field

from src.runtime.runner import RunManager
from tests.runs.test_handoffs import Step, TeamModel

BOT = "Sam"
ANSWER = "Xero is the best fit: £16 a month ([Xero](https://xero.example/pricing))."


def send_out(*names: str, **tasks: str) -> tuple[str, dict[str, Any]]:
    """The bot's call: a helper for each name, which the model then plays by that name's script."""
    briefs = [
        {"looking_for": f"{name}: price", "task": tasks.get(name, f"{name}: what does it cost a small bakery?")}
        for name in names
    ]
    return "web.helpers", {"helpers": briefs}


def search(query: str) -> Step:
    return "", [("web.search", {"query": query})]


def read(url: str) -> Step:
    return "", [("web.read", {"url": url})]


def page(name: str) -> str:
    return f"https://{name.lower()}.example/pricing"


class HelpingModel(TeamModel):
    """Plays the bot by `plans["Sam"]` and each helper by the first word of its task (`plans["Xero"]`); one
    without a script searches, reads the page found and reports. `before[name]` runs as that one is asked."""

    before: dict[str, Callable[[], Awaitable[None]]] = Field(default_factory=dict)
    offered: dict[str, list[str]] = Field(default_factory=dict)  # each one's tools, at its latest call
    tools_now: list[str] = Field(default_factory=list)

    @staticmethod
    def bot_of(messages: list[BaseMessage]) -> str:
        system = next((m.text for m in messages if isinstance(m, SystemMessage)), "")
        if not system.startswith("You are a helper of "):
            return TeamModel.bot_of(messages)
        return next(m.text for m in messages if isinstance(m, HumanMessage)).split(":", 1)[0]

    def bind_tools(self, tools: Any, *, tool_choice: str | None = None, **kwargs: Any) -> Any:
        # Each call gets its own copy, so helpers asked at the same time don't mix up their tools.
        return self.model_copy(update={"tools_now": [tool["function"]["name"] for tool in tools]})

    async def _astream(
        self, messages: list[BaseMessage], *args: Any, **kwargs: Any
    ) -> AsyncIterator[ChatGenerationChunk]:
        who = self.bot_of(messages)
        self.offered[who] = self.tools_now
        if before := self.before.get(who):
            await before()
        for chunk in self._chunks(messages):
            yield chunk

    def asked(self, who: str) -> int:
        """How many times the model was asked as this one."""
        return len(self.prompts.get(who, []))

    def helper(self, name: str, *steps: Step, report: str) -> None:
        self.plans[name] = list(steps)
        self.replies[name] = report


def a_bot_with_helpers(*names: str) -> HelpingModel:
    """Sam sends out a helper for each name; each searches, reads its page and reports; Sam answers."""
    model = HelpingModel()
    model.plans[BOT] = [("", [send_out(*names)])]
    model.replies[BOT] = ANSWER
    for name in names:
        model.helper(name, search(f"{name} pricing"), read(page(name)), report=f"£16 a month ([{name}]({page(name)}))")
    return model


class PretendWeb:
    """Every "https://{name}.example/pricing" is a page; a search finds the page of the name it starts with.
    `before_read(url)` runs before a page is given."""

    def __init__(self) -> None:
        self.opened: list[str] = []
        self.searched: list[str] = []
        self.before_read: Callable[[str], Awaitable[None]] | None = None
        self.missing: set[str] = set()

    async def search(self, ctx: ToolContext, *, query: str, recency: str) -> ToolResult:
        self.searched.append(query)
        name = query.split()[0]
        return {"query": query, "results": [{"title": f"{name} pricing", "url": page(name)}]}

    async def read(self, ctx: ToolContext, *, url: str, start: int) -> ToolResult:
        self.opened.append(url)
        if self.before_read:
            await self.before_read(url)
        if url in self.missing:
            raise NotDone("That page couldn't be found (404).")
        name = url.removeprefix("https://").split(".")[0].title()
        return {"title": f"{name} pricing", "url": url, "text": f"{name} costs £16 a month. " + "Small print. " * 300}


def all_at_once(how_many: int) -> Callable[[str], Awaitable[None]]:
    """Lets a page be read only once `how_many` are being read together: one at a time never gets past it."""
    waiting: list[str] = []
    all_in = asyncio.Event()

    async def wait(url: str) -> None:
        waiting.append(url)
        if len(waiting) == how_many:
            all_in.set()
        await asyncio.wait_for(all_in.wait(), timeout=5)

    return wait


def use(
    runs: RunManager, model: BaseChatModel, web: PretendWeb, *, others: dict[str, BaseChatModel] | None = None
) -> list[str]:
    """Runs ask `model` (or, for the model ids in `others`, that one) and read the pretend web. Returns the
    model ids asked for, as they are."""
    asked_for: list[str] = []

    async def model_for(_org: uuid.UUID, model_id: str, _requester: uuid.UUID | None = None) -> BaseChatModel:
        asked_for.append(model_id)
        return (others or {}).get(model_id, model)

    runs.model_for = model_for
    runs.web.search = web.search  # type: ignore[method-assign]
    runs.web.read = web.read  # type: ignore[method-assign]
    return asked_for


class Metered(BaseChatModel):
    """The same model with a price: each answer reports 1,000 tokens in and 100 out (a stand-in's costs nothing)."""

    plays: HelpingModel

    @property
    def _llm_type(self) -> str:
        return "metered"

    def bind_tools(self, tools: Any, *, tool_choice: str | None = None, **kwargs: Any) -> Any:
        return self.model_copy(update={"plays": self.plays.bind_tools(tools)})

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> ChatResult:
        return self.plays._generate(messages)

    async def _astream(
        self, messages: list[BaseMessage], *args: Any, **kwargs: Any
    ) -> AsyncIterator[ChatGenerationChunk]:
        async for chunk in self.plays._astream(messages):
            yield chunk
        used = UsageMetadata(input_tokens=1000, output_tokens=100, total_tokens=1100)
        yield ChatGenerationChunk(message=AIMessageChunk(content="", usage_metadata=used))
