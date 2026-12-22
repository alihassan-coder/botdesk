"""The model providers BotDesk supports, and how to talk to each one.

A provider id is a built-in kind ("anthropic", "openai", "gemini", "openrouter", "groq") or
"custom-<credential id>" for an OpenAI-compatible server an organization added. Model ids are
"<provider id>:<the provider's model id>", e.g. "groq:llama-3.3-70b-versatile" or
"custom-6f1c…:llama3.2:latest" (only the first colon separates the two).
"""

import uuid
from dataclasses import dataclass
from typing import Literal, get_args

from src.core.config import Settings
from src.model_providers.anthropic import AnthropicAdapter
from src.model_providers.base import ModelInfo, Pricing, ProviderAdapter, ProviderError, scrub
from src.model_providers.openai_compatible import CUSTOM, GEMINI, GROQ, OPENAI, OPENROUTER

__all__ = [
    "BUILT_IN",
    "CUSTOM_PREFIX",
    "ModelInfo",
    "Pricing",
    "ProviderAdapter",
    "ProviderError",
    "ProviderKind",
    "ProviderSpec",
    "adapter_for",
    "custom_id_of",
    "env_key",
    "keys_not_lent",
    "scrub",
    "spec_for",
]

ProviderKind = Literal["anthropic", "openai", "gemini", "openrouter", "groq", "custom"]
CUSTOM_PREFIX = "custom-"


@dataclass(frozen=True)
class ProviderSpec:
    kind: ProviderKind
    name: str
    hint: str  # one line for the provider's card in Settings → Models & keys
    keys_page: str = ""  # where people copy their key, and add credit
    billing_page: str = ""


BUILT_IN: dict[str, ProviderSpec] = {
    spec.kind: spec
    for spec in (
        ProviderSpec(
            "anthropic",
            "Anthropic",
            "Claude models. Get a key at platform.claude.com.",
            "platform.claude.com/settings/keys",
            "platform.claude.com/settings/billing",
        ),
        ProviderSpec(
            "openai",
            "OpenAI",
            "GPT models. Get a key at platform.openai.com.",
            "platform.openai.com/api-keys",
            "platform.openai.com/settings/organization/billing",
        ),
        ProviderSpec(
            "gemini",
            "Google Gemini",
            "Gemini models, and it has a free tier. Get a key at aistudio.google.com.",
            "aistudio.google.com/api-keys",
            "aistudio.google.com/billing",
        ),
        ProviderSpec(
            "openrouter",
            "OpenRouter",
            "Hundreds of models behind one key, some of them free. Get a key at openrouter.ai.",
            "openrouter.ai/settings/keys",
            "openrouter.ai/settings/credits",
        ),
        ProviderSpec(
            "groq",
            "Groq",
            "Fast open models, and it has a free tier. Get a key at console.groq.com.",
            "console.groq.com/keys",
            "console.groq.com/settings/billing",
        ),
    )
}
CUSTOM_SPEC = ProviderSpec("custom", "Custom", "Any OpenAI-compatible server: Ollama, LM Studio, vLLM.")
assert set(BUILT_IN) | {"custom"} == set(get_args(ProviderKind))

_ADAPTERS: dict[ProviderKind, ProviderAdapter] = {
    "anthropic": AnthropicAdapter(),
    "openai": OPENAI,
    "gemini": GEMINI,
    "openrouter": OPENROUTER,
    "groq": GROQ,
    "custom": CUSTOM,
}


def adapter_for(kind: ProviderKind) -> ProviderAdapter:
    return _ADAPTERS[kind]


def spec_for(kind: ProviderKind) -> ProviderSpec:
    return BUILT_IN.get(kind, CUSTOM_SPEC)


def custom_id_of(provider_id: str) -> uuid.UUID | None:
    """ "custom-<uuid>" → the credential's id; anything else → None."""
    if not provider_id.startswith(CUSTOM_PREFIX):
        return None
    try:
        return uuid.UUID(provider_id.removeprefix(CUSTOM_PREFIX))
    except ValueError:
        return None


def env_key(settings: Settings, kind: str) -> str:
    """The key this server lends to organizations without one (LEND_SERVER_KEYS), or ""."""
    return _key_in_environment(settings, kind) if settings.lend_server_keys else ""


def keys_not_lent(settings: Settings) -> list[str]:
    """The provider keys set on this server that no organization may use, by their variables' names."""
    if settings.lend_server_keys:
        return []
    return [f"{kind.upper()}_API_KEY" for kind in BUILT_IN if _key_in_environment(settings, kind)]


def _key_in_environment(settings: Settings, kind: str) -> str:
    keys = {
        "anthropic": settings.anthropic_api_key,
        "openai": settings.openai_api_key,
        "gemini": settings.gemini_api_key,
        "openrouter": settings.openrouter_api_key,
        "groq": settings.groq_api_key,
    }
    key = keys.get(kind)
    return key.get_secret_value() if key else ""
