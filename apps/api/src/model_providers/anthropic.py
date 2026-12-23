"""Anthropic, through its own API (not an OpenAI-compatible one), so Claude keeps its native features.

Models: `GET https://api.anthropic.com/v1/models` with `x-api-key` and `anthropic-version`.
Newest first; each has `display_name`, `max_input_tokens` (the context window), `max_tokens` (the most it
writes at once) and `capabilities`.
Deprecated and retired models are left out, since they're closed to new bots.
"""

import re
from typing import Any

import httpx
from langchain_core.language_models import BaseChatModel
from pydantic import SecretStr

from src.model_providers.base import HELLO, HELLO_MAX_TOKENS, ModelInfo, get_json, post_json
from src.model_providers.vision import takes_images

API_URL = "https://api.anthropic.com/v1/models"
MESSAGES_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2023-06-01"

# Models with preserved thinking: what Claude thought before a tool call is sent back with the tool's answer,
# sealed to the exact system prompt, tools and messages it was written after. When any of those changed since,
# Claude Sonnet and Opus 5.6 refuse the whole request (400) unless told to leave the old thinking out:
# https://platform.claude.com/docs/en/build-with-claude/preserved-thinking/prefix-checks
# A run keeps its prompt as it was and only adds to it, but some changes are meant: a tool it looked up, a bot
# edited while it works, old results cut short (`runtime/compaction.py`). Those must never end the run.
_PRESERVED_THINKING_FROM = {"fable": (5, 1), "mythos": (5, 1), "opus": (5, 5), "sonnet": (5, 5), "haiku": (5, 5)}
_VERSION = re.compile(r"claude-([a-z]+)-(\d{1,2})(?:-(\d{1,2}))?(?:-|$)")
THINKING_CONTROLS_BETA = "thinking-binding-controls-2026-08-01"
KEEP_GOING = {"type": "adaptive", "block_binding": {"prefix_mismatch_behavior": "drop_block"}}

# Anthropic has to be told how much a model may write. LangChain says 4,096 for a model newer than itself, and
# thinking counts: a long answer, or a file being saved, stopped in the middle. Every Claude with preserved
# thinking writes at least this much (platform.claude.com, models overview, read on 2026-12-23).
UNLISTED_MAX_OUTPUT = 64_000


def seals_its_thinking(model: str) -> bool:
    """Whether this Claude has preserved thinking (and so always thinks, as KEEP_GOING says)."""
    named = _VERSION.match(model)
    since = _PRESERVED_THINKING_FROM.get(named[1]) if named else None
    return named is not None and since is not None and (int(named[2]), int(named[3] or 0)) >= since


def _model_info(raw: dict[str, Any]) -> ModelInfo | None:
    if raw.get("lifecycle", "active") != "active" or not raw.get("id"):
        return None
    context, output = raw.get("max_input_tokens"), raw.get("max_tokens")
    images = (raw.get("capabilities") or {}).get("image_input") or {}
    return ModelInfo(
        model=str(raw["id"]),
        name=str(raw.get("display_name") or raw["id"]),
        context_window=context if isinstance(context, int) and context > 0 else None,
        vision=bool(images["supported"]) if "supported" in images else takes_images("anthropic", str(raw["id"])),
        max_output=output if isinstance(output, int) and output > 0 else None,
    )


def _headers(api_key: str) -> dict[str, str]:
    return {"x-api-key": api_key, "anthropic-version": API_VERSION}


class AnthropicAdapter:
    async def list_models(self, http: httpx.AsyncClient, api_key: str, base_url: str | None) -> list[ModelInfo]:
        body = await get_json(
            http,
            API_URL,
            api_key=api_key,
            headers=_headers(api_key),
            params={"limit": "1000"},
        )
        rows = body.get("data", []) if isinstance(body, dict) else []
        return [info for raw in rows if isinstance(raw, dict) and (info := _model_info(raw))]

    async def say_hello(self, http: httpx.AsyncClient, api_key: str, base_url: str | None, model: str) -> None:
        body = {"model": model, "max_tokens": HELLO_MAX_TOKENS, "messages": HELLO}
        await post_json(http, MESSAGES_URL, body, api_key=api_key, headers=_headers(api_key))

    def chat_model(
        self,
        model: str,
        api_key: str,
        base_url: str | None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        max_output: int | None = None,
    ) -> BaseChatModel:
        """`base_url` and `transport` are unused: Anthropic is only ever api.anthropic.com."""
        from src.model_providers.anthropic_chat import SafeChatAnthropic  # slow SDK: load on first use

        sealed = seals_its_thinking(model)
        return SafeChatAnthropic(
            model=model,
            anthropic_api_key=SecretStr(api_key),
            max_retries=2,
            max_tokens=max_output or (UNLISTED_MAX_OUTPUT if sealed else None),  # None: what LangChain knows
            thinking=dict(KEEP_GOING) if sealed else None,
            betas=[THINKING_CONTROLS_BETA] if sealed else None,
        )
