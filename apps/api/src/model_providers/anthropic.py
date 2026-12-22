"""Anthropic, through its own API (not an OpenAI-compatible one), so Claude keeps its native features.

Models: `GET https://api.anthropic.com/v1/models` with `x-api-key` and `anthropic-version`.
Newest first; each has `display_name`, `max_input_tokens` (the context window) and `capabilities`.
Deprecated and retired models are left out, since they're closed to new bots.
"""

from typing import Any

import httpx
from langchain_core.language_models import BaseChatModel
from pydantic import SecretStr

from src.model_providers.base import HELLO, HELLO_MAX_TOKENS, ModelInfo, get_json, post_json
from src.model_providers.vision import takes_images

API_URL = "https://api.anthropic.com/v1/models"
MESSAGES_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2023-06-01"

# Automatic prompt caching (https://platform.claude.com/docs/en/build-with-claude/prompt-caching):
# Anthropic caches the prompt up to its last block and moves that point forward as a run or chat
# grows, so each step reads the unchanged start (tools, instructions, history) at a tenth of the
# price or less. A 5-minute cache: a run's steps and a chat's replies come well within it, and
# writing one costs 1.25x (a 1-hour one costs 2x). Prices: `services/pricing.py`.
AUTO_CACHE = {"type": "ephemeral"}


def _model_info(raw: dict[str, Any]) -> ModelInfo | None:
    if raw.get("lifecycle", "active") != "active" or not raw.get("id"):
        return None
    context = raw.get("max_input_tokens")
    images = (raw.get("capabilities") or {}).get("image_input") or {}
    return ModelInfo(
        model=str(raw["id"]),
        name=str(raw.get("display_name") or raw["id"]),
        context_window=context if isinstance(context, int) and context > 0 else None,
        vision=bool(images["supported"]) if "supported" in images else takes_images("anthropic", str(raw["id"])),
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
        self, model: str, api_key: str, base_url: str | None, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> BaseChatModel:
        """`base_url` and `transport` are unused: Anthropic is only ever api.anthropic.com."""
        from src.model_providers.anthropic_chat import SafeChatAnthropic  # slow SDK: load on first use

        return SafeChatAnthropic(
            model=model,
            anthropic_api_key=SecretStr(api_key),
            max_retries=2,
            model_kwargs={"cache_control": dict(AUTO_CACHE)},  # sent as is: the top-level request field
        )
