"""What a model call costs, in US dollars.

Where prices come from:
- **OpenRouter** says what each model costs in its model list (cached by `ModelCatalog`).
- **Anthropic, OpenAI, Gemini, Groq** don't, so `PRICE_TABLE` below holds the common models.
  Prices change: edit the table when they do, and update `PRICES_CHECKED`.
- **Custom servers** have no price.

Prices are effective-dated. A model's entry is either its price (in effect since before
`PRICES_CHECKED`), or a list of `(effective_from, price)` steps, oldest first: the price used is
the last step whose date (midnight UTC) is at or before the call's time, so an announced change
switches by itself on the day. A step with no price (None) means the model stops being priced:
the provider retires it or routes it to another model.

A model missing from the table has an unknown price: its calls record tokens and no dollars, and
the web shows "price unknown" rather than a guess. Budgets can't stop what has no price.
"""

import re
from datetime import UTC, date, datetime

from src.model_providers import Pricing

PRICES_CHECKED = "2026-11-13"

# A model's price over time: `(effective_from, price)` steps, oldest first. None = no price from then.
PriceSteps = list[tuple[date, Pricing | None]]

# Changes the providers announced, as recorded in docs/ROADMAP.md (checked 2026-11-13 with the rest):
# Gemini 4 Carbon and Argon double on 2026-12-01; gemini-2.5-pro and gemini-2.5-flash are routed to
# other models on 2026-12-01 (to 3.8 Flash and 3.5 Flash-Lite), so we stop pricing them rather than
# guess how the provider bills the switched calls; gemini-3.8-flash doubles on 2027-01-01. Only the
# doubling and removal the roadmap states are applied; no other price is assumed.
DECEMBER_2026 = date(2026, 12, 1)
JANUARY_2027 = date(2027, 1, 1)


def _claude(input_per_mtok: float, output_per_mtok: float, cache_read_per_mtok: float | None = None) -> Pricing:
    """A Claude model's price. Its prompt cache (https://platform.claude.com/docs/en/build-with-claude/prompt-caching):
    a read costs 0.1x the input price unless the model has its own price, a 5-minute write 1.25x
    (BotDesk asks for the 5-minute cache, `model_providers/anthropic.py`)."""
    read = cache_read_per_mtok if cache_read_per_mtok is not None else round(input_per_mtok * 0.1, 6)
    return Pricing(input_per_mtok, output_per_mtok, read, round(input_per_mtok * 1.25, 6))


# US dollars per million tokens (input, output, and the prompt cache where known), standard rates
# without batch discounts. Keys are the provider's model id without a date suffix (see `_base_model`).
PRICE_TABLE: dict[str, dict[str, Pricing | PriceSteps]] = {
    # https://platform.claude.com/docs/en/about-claude/pricing
    "anthropic": {
        "claude-fable-5-2": _claude(8.0, 40.0, cache_read_per_mtok=0.20),
        "claude-mythos-5-2": _claude(8.0, 40.0, cache_read_per_mtok=0.20),
        "claude-fable-5-1": _claude(10.0, 50.0, cache_read_per_mtok=0.25),
        "claude-mythos-5-1": _claude(10.0, 50.0, cache_read_per_mtok=0.25),
        "claude-fable-5": _claude(10.0, 50.0),
        "claude-mythos-5": _claude(10.0, 50.0),
        "claude-opus-5-5": _claude(4.0, 20.0, cache_read_per_mtok=0.20),
        "claude-opus-5": _claude(5.0, 25.0),
        "claude-opus-4-8": _claude(5.0, 25.0),
        "claude-opus-4-7": _claude(5.0, 25.0),
        "claude-opus-4-6": _claude(5.0, 25.0),
        "claude-opus-4-5": _claude(5.0, 25.0),
        "claude-sonnet-5-5": _claude(2.0, 10.0, cache_read_per_mtok=0.10),
        "claude-sonnet-5": _claude(2.0, 10.0),
        "claude-sonnet-4-6": _claude(3.0, 15.0),
        "claude-sonnet-4-5": _claude(3.0, 15.0),
        "claude-haiku-5-5": _claude(0.10, 0.50),  # prompts up to 100K tokens
        "claude-haiku-4-5": _claude(1.0, 5.0),
    },
    # https://developers.openai.com/api/docs/pricing (formerly platform.openai.com/docs/pricing)
    "openai": {
        "gpt-6-astra": Pricing(10.0, 50.0),  # prompts up to 272K tokens
        "gpt-6.1-sol": Pricing(2.0, 10.0),  # prompts up to 272K tokens
        "gpt-6.1-terra": Pricing(1.0, 5.0),  # prompts up to 272K tokens
        "gpt-6-luna": Pricing(0.10, 0.50),  # prompts up to 272K tokens
        "gpt-5.5": Pricing(5.0, 30.0),  # prompts up to 272K tokens
        "gpt-5.4": Pricing(2.50, 15.0),  # prompts up to 272K tokens
        "gpt-5.4-mini": Pricing(0.75, 4.50),
        "gpt-5.4-nano": Pricing(0.20, 1.25),
        "gpt-5": Pricing(1.25, 10.0),
        "gpt-5-mini": Pricing(0.25, 2.0),
        "gpt-5-nano": Pricing(0.05, 0.40),
        "gpt-4.1": Pricing(2.0, 8.0),
        "gpt-4.1-mini": Pricing(0.40, 1.60),
        "gpt-4o": Pricing(2.50, 10.0),
        "gpt-4o-mini": Pricing(0.15, 0.60),
        "o3": Pricing(2.0, 8.0),
    },
    # https://ai.google.dev/gemini-api/docs/pricing (now served at aistudio.google.com/docs/pricing)
    "gemini": {
        "gemini-4-carbon": [(date.min, Pricing(2.0, 10.0)), (DECEMBER_2026, Pricing(4.0, 20.0))],
        "gemini-4-argon": [(date.min, Pricing(2.0, 10.0)), (DECEMBER_2026, Pricing(4.0, 20.0))],
        "gemini-4-hydrogen": Pricing(1.50, 7.50),
        "gemini-3.8-flash": [(date.min, Pricing(0.75, 3.75)), (JANUARY_2027, Pricing(1.50, 7.50))],
        "gemini-3.5-flash-lite": Pricing(0.30, 2.50),
        "gemini-3.1-pro-preview": Pricing(2.0, 12.0),  # prompts up to 200K tokens
        "gemini-3.1-flash-lite": Pricing(0.25, 1.50),  # text, image and video input
        # Prompts up to 200K. Deprecated: routes to 3.8 Flash from 2026-12-01.
        "gemini-2.5-pro": [(date.min, Pricing(1.25, 10.0)), (DECEMBER_2026, None)],
        # Deprecated: routes to 3.5 Flash-Lite from 2026-12-01.
        "gemini-2.5-flash": [(date.min, Pricing(0.30, 2.50)), (DECEMBER_2026, None)],
        "gemini-2.5-flash-lite": Pricing(0.10, 0.40),
    },
    # https://console.groq.com/docs/models (groq.com/pricing links here for per-model prices). The
    # gpt-oss models cache prompts by themselves, at half the input price for what they read
    # (https://console.groq.com/docs/prompt-caching); writing costs nothing extra.
    "groq": {
        "openai/gpt-oss-120b": Pricing(0.15, 0.60, cache_read_per_mtok=0.075),
        "openai/gpt-oss-20b": Pricing(0.075, 0.30, cache_read_per_mtok=0.0375),
        "qwen/qwen3.8-27b": Pricing(0.80, 4.0),
    },
}

# "claude-sonnet-4-5-20250929", "gpt-4o-2024-08-06", "claude-3-5-haiku-latest" → the base id.
_DATE_SUFFIX = re.compile(r"-(\d{8}|\d{4}-\d{2}-\d{2}|latest)$")

# Before a call we don't know how long the answer will be; budgets count this many output tokens.
ESTIMATED_OUTPUT_TOKENS = 500
CHARS_PER_TOKEN = 4  # a rough rule for English text; only used for the estimate before a call


def _base_model(model: str) -> str:
    return _DATE_SUFFIX.sub("", model.removeprefix("models/"))


def table_price(provider_kind: str, model: str, *, at: datetime | None = None) -> Pricing | None:
    """The price from `PRICE_TABLE` in effect at `at` (default: now), or None when the model isn't
    in it or has no price then (an unknown price). Only an exact match (after dropping a date
    suffix) counts: "gpt-4o" never prices "gpt-4o-mini"."""
    entry = PRICE_TABLE.get(provider_kind, {}).get(_base_model(model))
    if entry is None or isinstance(entry, Pricing):
        return entry
    day = (at or datetime.now(UTC)).astimezone(UTC).date()
    in_effect = [price for effective_from, price in entry if effective_from <= day]
    return in_effect[-1] if in_effect else None


def cost_usd(
    pricing: Pricing | None,
    input_tokens: int,
    output_tokens: int,
    *,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
) -> float | None:
    """What these tokens cost, or None when the price is unknown.

    `input_tokens` is the whole prompt, as LangChain reports it for every provider: the tokens read
    from the prompt cache and written to it are part of it, and cost their own price when the
    model has one (the full input price otherwise)."""
    if pricing is None:
        return None
    read = min(cache_read_tokens, input_tokens)
    written = min(cache_write_tokens, input_tokens - read)
    read_price = pricing.input_per_mtok if pricing.cache_read_per_mtok is None else pricing.cache_read_per_mtok
    write_price = pricing.input_per_mtok if pricing.cache_write_per_mtok is None else pricing.cache_write_per_mtok
    return (
        (input_tokens - read - written) * pricing.input_per_mtok
        + read * read_price
        + written * write_price
        + output_tokens * pricing.output_per_mtok
    ) / 1_000_000


def estimate_usd(pricing: Pricing | None, prompt_chars: int) -> float:
    """A small, cautious guess at a call's cost before it's made: the prompt, plus a short answer.
    Zero when the price is unknown."""
    return cost_usd(pricing, prompt_chars // CHARS_PER_TOKEN, ESTIMATED_OUTPUT_TOKENS) or 0.0
