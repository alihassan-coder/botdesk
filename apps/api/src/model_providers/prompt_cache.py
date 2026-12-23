"""Where a prompt stays the same, so providers can keep it: they charge a tenth or less for the start of a
prompt they read a moment ago, as long as it's the very same.

The prompt builder (`runtime/prompt.py`) marks the ends of the parts that won't change with `cache_point`,
and each provider's model turns the marks into what its API takes:

- **Anthropic**, and Claude through **OpenRouter**, keep nothing unless asked: a `cache_control` on each marked
  message, and one for the whole request, whose end moves along as the run grows.
- **OpenAI** keeps every prompt from about 1,000 tokens by itself. The bot's stable start names its key
  (`prompt_cache_key`), so a bot's calls reach the machine that holds it.
- **Gemini** and **Groq** (its gpt-oss models) do it by themselves and take no marks.

A prompt without marks is one nobody will send again (a summary, a check, a key's test): keeping it costs
extra with Anthropic, so nothing is asked for. Docs, read on 2026-12-23: platform.claude.com
(build-with-claude/prompt-caching), developers.openai.com (guides/prompt-caching), openrouter.ai
(best-practices/prompt-caching), aistudio.google.com (docs/caching), console.groq.com (docs/prompt-caching)."""

import hashlib
from collections.abc import Sequence
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, SystemMessage

CACHE_POINT = "cache_point"  # in a message's `additional_kwargs`: BotDesk's own, never sent

# The 5-minute cache: a run's steps and a chat's replies come well within it, and every read starts the five
# minutes again. Writing it costs 1.25x the input price; the 1-hour one costs 2x (`services/pricing.py`).
CACHE_CONTROL = {"type": "ephemeral"}


def cache_point[M: BaseMessage](message: M) -> M:
    """`message`, marked: the prompt up to its end will be sent again as it is."""
    return message.model_copy(update={"additional_kwargs": {**message.additional_kwargs, CACHE_POINT: True}})


def without_cache_points(messages: Sequence[BaseMessage]) -> list[BaseMessage]:
    """The same prompt, for a call nobody will build on."""
    return [
        message.model_copy(
            update={"additional_kwargs": {k: v for k, v in message.additional_kwargs.items() if k != CACHE_POINT}}
        )
        for message in messages
    ]


def has_cache_points(messages: Sequence[BaseMessage]) -> bool:
    return any(CACHE_POINT in message.additional_kwargs for message in messages)


def with_cache_control(messages: Sequence[BaseMessage], *, on_replies: bool = True) -> list[BaseMessage]:
    """The messages with Anthropic's `cache_control` on the last block of each marked one. Without `on_replies`,
    a marked reply of the bot's passes its mark to the message before it."""
    controlled = list(messages)
    for i, message in enumerate(messages):
        if CACHE_POINT not in message.additional_kwargs:
            continue
        while i > 0 and not on_replies and isinstance(controlled[i], AIMessage):
            i -= 1
        controlled[i] = _controlled(messages[i])
    return controlled


def _controlled(message: BaseMessage) -> BaseMessage:
    content = message.content
    blocks: list[Any] = [{"type": "text", "text": content}] if isinstance(content, str) else list(content)
    if not content or not isinstance(blocks[-1], dict):
        return message
    return message.model_copy(update={"content": [*blocks[:-1], {**blocks[-1], "cache_control": dict(CACHE_CONTROL)}]})


def cache_key(messages: Sequence[BaseMessage]) -> str:
    """The same for every call that starts with the same instructions: a bot's own. It says nothing about them."""
    instructions = next((message.text for message in messages if isinstance(message, SystemMessage)), "")
    return f"botdesk-{hashlib.sha256(instructions.encode()).hexdigest()[:32]}"
