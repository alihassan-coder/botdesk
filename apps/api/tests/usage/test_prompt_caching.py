"""Prompt caching on the wire: providers charge a tenth or less for the start of a prompt they have just read, up
to the first thing that changed. So a call asks for it where a provider wants to be asked, and a prompt that is
sent once isn't kept. No network: the providers' answers come from fake APIs (`tests/support`).

`tests/runs/test_append_only_prompt.py` proves that a run's prompts share their start."""

from typing import Any

import httpx2
import pytest
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage, HumanMessage, SystemMessage

from src.model_providers import Pricing, ProviderKind
from src.model_providers.anthropic import THINKING_CONTROLS_BETA, seals_its_thinking
from src.model_providers.prompt_cache import cache_point
from src.runtime.chat_model import cache_tokens
from src.services import pricing
from tests.support.anthropic_fake import claude_stream, claude_with, sent_body
from tests.support.openai_fake import FakeChatApi

KEEP = {"type": "ephemeral"}
A_RUNS_PROMPT: list[BaseMessage] = [
    cache_point(SystemMessage("You are Scout.")),
    HumanMessage("Find the invoice"),
    cache_point(AIMessage("It's inv-4471.")),
    HumanMessage("[BotDesk] Today is Tuesday."),
    HumanMessage("Send it to Sara"),
]


async def _sent_to_claude(
    messages: list[BaseMessage], model: str = "claude-sonnet-5-5"
) -> tuple[httpx2.Request, AIMessageChunk]:
    sent: list[httpx2.Request] = []

    def anthropic_api(request: httpx2.Request) -> httpx2.Response:
        sent.append(request)
        return claude_stream("Hello!", usage={"input_tokens": 12, "cache_read_input_tokens": 2_048})

    answer: AIMessageChunk | None = None
    async for chunk in claude_with(anthropic_api, model).astream(messages):  # as a run reads it
        assert isinstance(chunk, AIMessageChunk)
        answer = chunk if answer is None else answer + chunk
    assert answer is not None
    return sent[0], answer


async def test_claude_is_asked_to_keep_the_instructions_the_settled_chat_and_the_run_so_far() -> None:
    request, answer = await _sent_to_claude(A_RUNS_PROMPT)

    body = sent_body(request)
    assert body["system"] == [{"type": "text", "text": "You are Scout.", "cache_control": KEEP}]
    asked, answered, now = body["messages"]
    assert "cache_control" not in str(asked) and "cache_control" not in str(now)
    assert answered["content"] == [{"type": "text", "text": "It's inv-4471.", "cache_control": KEEP}]
    assert body["cache_control"] == KEEP  # the end of the prompt, which moves along as the run grows
    assert "cache_point" not in str(body)
    # What it read from the cache counts apart from the rest of the prompt.
    assert answer.text == "Hello!" and answer.usage_metadata is not None
    assert answer.usage_metadata["input_tokens"] == 12 + 2_048
    assert cache_tokens(answer.usage_metadata) == (2_048, 0)


async def test_a_prompt_that_is_sent_once_isnt_kept() -> None:
    """Writing it to the cache costs a quarter more, and nobody would read it again."""
    request, _ = await _sent_to_claude([SystemMessage("Sum this chat up."), HumanMessage("Ali: hi")])
    assert "cache_control" not in str(sent_body(request))


@pytest.mark.parametrize(
    ("model", "sealed"),
    [
        ("claude-sonnet-5-6", True),
        ("claude-opus-5-5", True),
        ("claude-haiku-5-5", True),
        ("claude-fable-5-2", True),
        ("claude-mythos-5-1", True),
        ("claude-opus-6", True),
        ("claude-sonnet-5", False),
        ("claude-opus-5", False),
        ("claude-fable-5", False),
        ("claude-haiku-4-5-20251001", False),
        ("claude-3-5-sonnet-latest", False),
    ],
)
async def test_a_changed_prompt_never_ends_the_run_of_a_claude_that_seals_its_thinking(
    model: str, sealed: bool
) -> None:
    """Those refuse a request whose start changed since they thought, unless told to leave the thinking out."""
    assert seals_its_thinking(model) is sealed
    request, _ = await _sent_to_claude(A_RUNS_PROMPT, model)

    body = sent_body(request)
    if sealed:
        assert body["thinking"] == {"type": "adaptive", "block_binding": {"prefix_mismatch_behavior": "drop_block"}}
        assert request.headers["anthropic-beta"] == THINKING_CONTROLS_BETA
    else:
        assert "thinking" not in body and "anthropic-beta" not in request.headers


async def _sent_as_openai(kind: ProviderKind, model: str, messages: list[BaseMessage]) -> dict[str, Any]:
    api = FakeChatApi([{"content": "Hello!"}])
    async for _ in api.model(kind, model).astream(messages):
        pass
    return api.sent[0]


async def test_openai_gets_one_key_for_all_calls_of_a_bot() -> None:
    first = await _sent_as_openai("openai", "gpt-5.5", A_RUNS_PROMPT)
    later = await _sent_as_openai("openai", "gpt-5.5", [*A_RUNS_PROMPT[:1], HumanMessage("Another chat")])
    other = await _sent_as_openai("openai", "gpt-5.5", [cache_point(SystemMessage("You are Mia.")), HumanMessage("Hi")])
    assert first["prompt_cache_key"] == later["prompt_cache_key"] != other["prompt_cache_key"]
    assert "Scout" not in first["prompt_cache_key"] and len(first["prompt_cache_key"]) <= 64
    once = await _sent_as_openai("openai", "gpt-5.5", [SystemMessage("Sum this chat up."), HumanMessage("Ali: hi")])
    assert "prompt_cache_key" not in once


async def test_claude_through_openrouter_is_asked_too_and_the_others_do_it_by_themselves() -> None:
    claude = await _sent_as_openai("openrouter", "anthropic/claude-sonnet-5.6", A_RUNS_PROMPT)
    assert claude["cache_control"] == KEEP
    system, asked, answered, *_ = claude["messages"]
    assert system["content"] == [{"type": "text", "text": "You are Scout.", "cache_control": KEEP}]
    # It takes marks on people's messages, not on the bot's own.
    assert asked["content"] == [{"type": "text", "text": "Find the invoice", "cache_control": KEEP}]
    assert "cache_control" not in str(answered)

    others: list[tuple[ProviderKind, str]] = [
        ("openrouter", "openai/gpt-6-sol"),
        ("gemini", "gemini-3.5-flash"),
        ("groq", "openai/gpt-oss-120b"),
    ]
    for kind, model in others:
        body = await _sent_as_openai(kind, model, A_RUNS_PROMPT)
        assert "cache" not in str(body), model  # a field they don't know could be refused
        assert body["messages"][0]["content"] == "You are Scout."


def _a_run(price: Pricing, *, held: int) -> tuple[float, float]:
    """What a run costs without a prompt cache and with one, which holds the first `held` tokens already: each
    step reads what the step before sent and writes what came since."""
    plain = cached = 0.0
    for step in range(10):
        prompt, output = 6_000 + 2_000 + step * 1_200, 300
        plain += pricing.cost_usd(price, prompt, output) or 0.0
        new = prompt - held
        cached += pricing.cost_usd(price, prompt, output, cache_read_tokens=held, cache_write_tokens=new) or 0.0
        held = prompt
    return plain, cached


@pytest.mark.parametrize(
    ("model", "first", "next_one"),
    [
        ("anthropic:claude-sonnet-5-6", 0.70, 0.75),
        ("anthropic:claude-haiku-4-5", 0.66, 0.71),
        ("openai:gpt-6-sol", 0.66, 0.71),
    ],
)
def test_what_a_typical_run_of_ten_steps_saves(model: str, first: float, next_one: float) -> None:
    """A calculation, not a measurement (docs/backend/README.md, "Prompt caching"): 6,000 tokens of tools and
    instructions, 2,000 of chat, 1,200 more at each step (a tool call and its result), 300 written per step.
    `first`: nothing was held yet. `next_one`: minutes later, when the tools and instructions still are."""
    price = pricing.table_price(*model.split(":"))
    assert price is not None
    for held, saved in ((0, first), (6_000, next_one)):
        plain, cached = _a_run(price, held=held)
        assert 1 - cached / plain == pytest.approx(saved, abs=0.005)
