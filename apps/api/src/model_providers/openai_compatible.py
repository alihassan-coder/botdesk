"""Providers that speak OpenAI's API: OpenAI itself, Google Gemini, OpenRouter, Groq, and custom
servers (Ollama, LM Studio, vLLM). One adapter with a base URL, plus a small per-provider rule for
which models to keep and how to read their details.

Models come from `GET {base}/models` with `Authorization: Bearer <key>`. Chat goes through
LangChain's `ChatOpenAI` pointed at the same base URL, so no extra packages are needed (`openai_chat.py`
adds what Gemini and OpenRouter need on top).
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any, Literal

import httpx
from langchain_core.language_models import BaseChatModel
from pydantic import SecretStr

from src.model_providers.base import (
    CHAT_TIMEOUT,
    HELLO,
    HELLO_MAX_TOKENS,
    ModelInfo,
    Pricing,
    ProviderError,
    chat_http_client,
    get_json,
    post_json,
    sync_chat_http_client,
)
from src.model_providers.vision import takes_images

# Local servers like Ollama take no key, but the OpenAI client insists on one.
NO_KEY = "not-needed"

ModelReader = Callable[[dict[str, Any]], ModelInfo | None]


def _plain(raw: dict[str, Any]) -> ModelInfo | None:
    """Most servers only give an id; some say how much the model reads (vLLM, LM Studio…)."""
    model = str(raw.get("id") or "")
    return ModelInfo(model=model, name=model, context_window=_window(raw)) if model else None


def _window(raw: dict[str, Any]) -> int | None:
    given = (raw.get(name) for name in ("context_window", "context_length", "max_model_len", "max_context_length"))
    return next((tokens for tokens in given if isinstance(tokens, int) and tokens > 0), None)


_NOT_CHAT = ("embedding", "tts", "whisper", "dall-e", "moderation", "audio", "realtime", "transcribe", "image")


def _openai(raw: dict[str, Any]) -> ModelInfo | None:
    """OpenAI lists every model it has; keep the chat families (gpt-*, o1/o3/o4…, chatgpt-*)."""
    info = _plain(raw)
    if info is None or any(word in info.model for word in _NOT_CHAT):
        return None
    if not re.match(r"^(gpt-|chatgpt-|o\d)", info.model):
        return None
    return replace(info, vision=takes_images("openai", info.model))


_GEMINI_NOT_CHAT = ("embedding", "tts", "audio", "live", "image", "imagen", "veo", "aqa")


def _gemini(raw: dict[str, Any]) -> ModelInfo | None:
    """Google's OpenAI-compatible list names models "models/gemini-…"; chat wants the bare id."""
    model = str(raw.get("id") or "").removeprefix("models/")
    if not model.startswith(("gemini", "gemma")) or any(word in model for word in _GEMINI_NOT_CHAT):
        return None
    return ModelInfo(model=model, name=str(raw.get("display_name") or model), vision=takes_images("gemini", model))


def _per_million(price: Any) -> float | None:
    """OpenRouter prices are strings in dollars per token; -1 means "it varies"."""
    try:
        value = float(price)
    except (TypeError, ValueError):
        return None
    return round(value * 1_000_000, 4) if value >= 0 else None


def _openrouter(raw: dict[str, Any]) -> ModelInfo | None:
    """OpenRouter gives a name, context length, prices and what the model reads; keep them. Left out:
    batch prices (`:batch`, not for chat) and models that can't call tools, when it says so."""
    info = _plain(raw)
    if info is None or info.model.endswith(":batch"):
        return None
    parameters = raw.get("supported_parameters")
    if isinstance(parameters, list) and "tools" not in parameters:
        return None
    reads = (raw.get("architecture") or {}).get("input_modalities")
    pricing = raw.get("pricing") or {}
    prompt, completion = _per_million(pricing.get("prompt")), _per_million(pricing.get("completion"))
    cache_read, cache_write = (_per_million(pricing.get(name)) for name in ("input_cache_read", "input_cache_write"))
    return ModelInfo(
        model=info.model,
        name=str(raw.get("name") or info.model),
        context_window=info.context_window,
        pricing=Pricing(prompt, completion, cache_read, cache_write)
        if prompt is not None and completion is not None
        else None,
        vision="image" in reads if isinstance(reads, list) else None,
    )


def _is_free(info: ModelInfo) -> bool:
    price = info.pricing
    return price is not None and price.input_per_mtok == 0 and price.output_per_mtok == 0


_GROQ_NOT_CHAT = ("whisper", "tts", "orpheus", "guard", "playai")


def _groq(raw: dict[str, Any]) -> ModelInfo | None:
    """Groq also serves speech and safety models; keep the chat ones that are switched on."""
    info = _plain(raw)
    if info is None or raw.get("active") is False or any(word in info.model for word in _GROQ_NOT_CHAT):
        return None
    return replace(info, vision=takes_images("groq", info.model))


def _bearer(api_key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {api_key}"} if api_key else {}


@dataclass(frozen=True)
class OpenAICompatibleAdapter:
    """`base_url` is fixed for the built-in providers; custom servers pass theirs in each call."""

    base_url: str | None
    read_model: ModelReader = _plain
    sort_by_name: bool = True
    # Ask for token counts at the end of a streamed reply (`stream_options.include_usage`), which
    # usage records need. The built-in providers support it; custom servers may refuse the field.
    stream_usage: bool = True
    # False: always Chat Completions. LangChain moves models with some names ("gpt-6…", "…codex") to
    # OpenAI's Responses API by itself, which only OpenAI is sure to have.
    responses_api: bool | None = False
    # Whose own fields the chat model speaks, beyond Chat Completions (`openai_chat.py`).
    own_fields_of: Literal["openai", "gemini", "openrouter"] | None = None

    def _base(self, base_url: str | None) -> str:
        base = (self.base_url or base_url or "").rstrip("/")
        if not base:
            raise ProviderError("it has no base URL")
        return base

    async def list_models(self, http: httpx.AsyncClient, api_key: str, base_url: str | None) -> list[ModelInfo]:
        body = await get_json(http, f"{self._base(base_url)}/models", api_key=api_key, headers=_bearer(api_key))
        rows = body.get("data", []) if isinstance(body, dict) else body if isinstance(body, list) else []
        models = [info for raw in rows if isinstance(raw, dict) and (info := self.read_model(raw))]
        return sorted(models, key=lambda m: m.name.lower()) if self.sort_by_name else models

    async def say_hello(self, http: httpx.AsyncClient, api_key: str, base_url: str | None, model: str) -> None:
        url = f"{self._base(base_url)}/chat/completions"
        body = {"model": model, "max_completion_tokens": HELLO_MAX_TOKENS, "messages": HELLO}
        await post_json(http, url, body, api_key=api_key, headers=_bearer(api_key))

    def chat_model(
        self,
        model: str,
        api_key: str,
        base_url: str | None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        max_output: int | None = None,
    ) -> BaseChatModel:
        """Our own HTTP clients: they never follow redirects, time out, and send a custom
        server's requests through `transport` (see `chat_http_client`). `max_output` is unused:
        these APIs let a model write as much as it can."""
        from langchain_openai import ChatOpenAI  # slow SDK: load on first use

        from src.model_providers.openai_chat import GeminiChat, OpenAIChat, OpenRouterChat

        classes = {None: ChatOpenAI, "openai": OpenAIChat, "gemini": GeminiChat, "openrouter": OpenRouterChat}
        chat_class = classes[self.own_fields_of]
        return chat_class(
            model_name=model,
            openai_api_key=SecretStr(api_key or NO_KEY),
            openai_api_base=self._base(base_url),
            max_retries=2,
            timeout=CHAT_TIMEOUT,
            stream_usage=self.stream_usage,
            use_responses_api=self.responses_api,
            http_client=sync_chat_http_client(transport),
            http_async_client=chat_http_client(transport),
        )


class OpenRouterAdapter(OpenAICompatibleAdapter):
    async def list_models(self, http: httpx.AsyncClient, api_key: str, base_url: str | None) -> list[ModelInfo]:
        """OpenRouter shows its list to anyone, so its key page is asked too: whether it knows the key,
        and whether the account ever bought credit. One that didn't can use only the free models; the
        others stay in the list, since that's also where prices are read."""
        free_only = False
        try:
            answer = await get_json(http, f"{self._base(base_url)}/key", api_key=api_key, headers=_bearer(api_key))
            account = answer.get("data") if isinstance(answer, dict) else None
            free_only = isinstance(account, dict) and account.get("is_free_tier") is True
        except ProviderError as error:
            if error.code == "provider_key_invalid":
                raise
        models = await super().list_models(http, api_key, base_url)
        return [replace(info, needs_credit=not _is_free(info)) for info in models] if free_only else models


OPENAI = OpenAICompatibleAdapter("https://api.openai.com/v1", _openai, responses_api=None, own_fields_of="openai")
GEMINI = OpenAICompatibleAdapter(
    "https://generativelanguage.googleapis.com/v1beta/openai", _gemini, own_fields_of="gemini"
)
OPENROUTER = OpenRouterAdapter("https://openrouter.ai/api/v1", _openrouter, own_fields_of="openrouter")
GROQ = OpenAICompatibleAdapter("https://api.groq.com/openai/v1", _groq)
CUSTOM = OpenAICompatibleAdapter(None, stream_usage=False)
