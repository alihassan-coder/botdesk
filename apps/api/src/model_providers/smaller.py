"""The smaller model of the same provider that a bot's helpers read with (ADR 0047): reading pages and noting
what they say doesn't need the bot's own model, and costs a tenth as much on this one. The same models search
the web for bots already (`web_search.py`). Only where the step down is plain and the key is the same; for any
other model (Gemini and Groq, whose free keys decide which models answer, a custom server, a model that is
small already) the answer is None, and the helpers use the bot's own.
"""

import re

# Which models step down, per provider, and to what. Read from the providers' model pages on 2026-12-23.
_CLAUDE, _GPT = r"claude-(?:sonnet|opus|fable|mythos)-", r"gpt-6(?:\.\d+)?-(?:sol|terra|astra)"
_SMALLER: dict[str, tuple[tuple[re.Pattern[str], str], ...]] = {
    "anthropic": ((re.compile(_CLAUDE), "claude-haiku-5-5"),),
    "openai": ((re.compile(_GPT), "gpt-6-luna"),),
    "openrouter": (
        (re.compile(f"anthropic/{_CLAUDE}"), "anthropic/claude-haiku-5.5"),
        (re.compile(f"openai/{_GPT}"), "openai/gpt-6-luna"),
    ),
}


def smaller_model(model_id: str) -> str | None:
    """The smaller model for `model_id` ("anthropic:claude-sonnet-5-6"), or None to use that one."""
    provider, _, model = model_id.partition(":")
    for larger, smaller in _SMALLER.get(provider, ()):
        if larger.match(model):
            return f"{provider}:{smaller}"
    return None
