"""Prompt caching on the wire: a Claude call asks Anthropic to cache the prompt, so the next step of a
run (or the next message in a chat) reads the unchanged start of the prompt at a tenth of the price.
No network: Anthropic's answer comes from a fake API (`tests/support/anthropic_fake.py`)."""

from typing import Any

import httpx2
from langchain_core.messages import AIMessageChunk, HumanMessage, SystemMessage

from src.runtime.chat_model import cache_tokens
from tests.support.anthropic_fake import claude_stream, claude_with, sent_body


async def test_a_claude_call_asks_anthropic_to_cache_the_prompt() -> None:
    sent: list[dict[str, Any]] = []

    def anthropic_api(request: httpx2.Request) -> httpx2.Response:
        sent.append(sent_body(request))
        return claude_stream("Hello!", usage={"input_tokens": 12, "cache_read_input_tokens": 2_048})

    claude = claude_with(anthropic_api)
    answer: AIMessageChunk | None = None
    async for chunk in claude.astream([SystemMessage("You are Scout."), HumanMessage("Hi")]):  # as a run reads it
        answer = chunk if answer is None else answer + chunk

    # Automatic caching: Anthropic puts the cache point on the last block and moves it forward as
    # the conversation grows (prompt-caching docs, "Automatic vs explicit breakpoints").
    assert sent[0]["cache_control"] == {"type": "ephemeral"}
    assert answer is not None and answer.text == "Hello!"
    # What it read from the cache counts apart from the rest of the prompt.
    assert answer.usage_metadata is not None
    assert answer.usage_metadata["input_tokens"] == 12 + 2_048
    assert cache_tokens(answer.usage_metadata) == (2_048, 0)
