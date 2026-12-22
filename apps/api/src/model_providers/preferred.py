"""The model BotDesk picks from a provider when nobody chose one: good at working with tools, at a
price for everyday use rather than the provider's largest. Read from the providers' model pages
on 2026-12-22; newest first, so an account that doesn't have the newest yet gets the one before.
"""

import re
from collections.abc import Sequence

from src.model_providers.base import ModelInfo

PREFERRED: dict[str, tuple[str, ...]] = {
    "anthropic": ("claude-sonnet-5-6", "claude-sonnet-5-5", "claude-sonnet-5", "claude-sonnet-4-6", "claude-haiku-5-5"),
    "openai": ("gpt-6.2-sol", "gpt-6.1-sol", "gpt-6-sol", "gpt-6.1-terra", "gpt-5.6-terra", "gpt-5.4", "gpt-6-luna"),
    # Only models a free key may use: Carbon, Neon and 3.1 Pro need billing, and a key doesn't say.
    "gemini": ("gemini-helium", "gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite"),
    "openrouter": (
        "anthropic/claude-sonnet-5.6",
        "openai/gpt-6.2-sol",
        "google/gemini-helium",
        "openrouter/auto",
        "openrouter/free",  # an account without credit has only free models in its list
    ),
    "groq": ("openai/gpt-oss-120b", "qwen/qwen3.8-27b", "openai/gpt-oss-20b", "llama-3.3-70b-versatile"),
}


# A custom server lists everything it serves: models that embed, rank, listen or speak can't chat.
_NOT_CHAT = re.compile(
    r"embed|minilm|rerank|colbert|whisper|\btts\b|\bstt\b|moderation|guard|(?:^|[/_-])(?:bge|gte|e5|clip)(?:[_-]|$)",
    re.IGNORECASE,
)


def preferred_model(kind: str, models: Sequence[ModelInfo] | None) -> ModelInfo | None:
    """The best of the models this provider offers this account right now, or None when it offers none that
    chat. `models` is None when its list can't be read just now: then our first choice, unless it's a
    custom server."""
    choices = PREFERRED.get(kind, ())
    if models is None:
        return ModelInfo(choices[0], choices[0]) if choices else None
    offered = {info.model: info for info in models if not info.needs_credit}
    found = next((offered[model] for model in choices if model in offered), None)
    return found or next((info for model, info in offered.items() if not _NOT_CHAT.search(model)), None)
