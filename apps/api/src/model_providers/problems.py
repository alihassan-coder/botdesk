"""What went wrong with a provider, as a code the web can act on (it picks the button: Retry, Change
model, Add a key). Used for a run's failed model call and for the check of a key someone pastes.

Providers agree on little: a wrong key is a 401 at most of them but a 400 at Gemini, and an empty
account is a 402, a 429 or a 400. So the status is read together with what the provider said. The
codes and words come from their own error pages (read 2026-12-22):
platform.claude.com/docs/en/api/errors, developers.openai.com/api/docs/guides/error-codes,
aistudio.google.com/docs/api-errors, openrouter.ai/docs/api/reference/errors, console.groq.com/docs/errors.
"""

import re
from collections.abc import Iterator
from typing import Any, Literal

ProblemCode = Literal[
    "provider_key_invalid",  # wrong or revoked: replace the key
    "provider_no_credit",  # the account or the key has nothing left to spend: waiting won't help
    "provider_rate_limited",  # too much at once: wait, then try again
    "model_unavailable",  # gone, never there, not on this plan, or can't do what bots need
    "context_too_long",  # the chat and the tools are more than the model takes
    "no_model",  # nothing to ask at all: no key, no local agent
]

# The key itself, or the account behind it, can't be used. Anything else says nothing about the key.
BAD_KEY: frozenset[ProblemCode] = frozenset({"provider_key_invalid", "provider_no_credit"})

_WRONG_KEY = (
    "invalid api key",
    "incorrect api key",
    "invalid x-api-key",
    "api key not valid",
    "pass a valid api key",
    "api_key_invalid",
    "api key expired",
    "reported as leaked",
)
_NO_CREDIT = (
    "insufficient_quota",
    "credit_balance_exhausted",
    "spend_limit",  # OpenAI's organization, project and key limits; Anthropic's enforced_spend_limit_reached
    "organization_usage_limit_exceeded",
    "credit balance is too low",  # Anthropic answers 400
    "reached your specified api usage limits",  # Anthropic, a limit people set themselves
    "billing_error",
    "payment_required",
    "insufficient credits",  # OpenRouter
    "requires more credits",
    "key limit exceeded",
    "openrouter_key_limit",
    "credits are depleted",  # Gemini's prepaid credits
    "blocked_api_access",  # Groq, past the spend limit
)
# How providers say the prompt is longer than the model reads (OpenAI, Anthropic, Gemini, others).
_TOO_LONG = (
    "maximum context length",
    "context_length_exceeded",
    "context length exceeded",
    "prompt is too long",
    "input is too long",
    "exceeds the context window",
)
# Gemini: "The input token count (1048577) exceeds the maximum number of tokens allowed".
_GEMINI_TOO_LONG = re.compile(r"input token count \(\d+\) exceeds")
_TOO_MANY_TOOLS = ("maximum number of items is 128", "too many tools")
# How they say the model can't call tools at all (not that one tool's schema was refused).
_NO_TOOLS = (
    "does not support tools",
    "doesn't support tools",
    "does not support tool use",
    "does not support function calling",
    "tool use is not supported",
    "tools are not supported",
    "tool calling is not supported",
    "function calling is not enabled",
    "tools is not available",
    "support tool use",  # OpenRouter: "No endpoints found that support tool use"
)
_NO_SUCH_MODEL = (
    "model_not_found",
    "does not exist",
    "model_decommissioned",
    "has been decommissioned",
    "is not a valid model id",  # OpenRouter answers 400
    "not found for api version",  # Gemini
    "does not have access to model",
)
# Gemini, for a model that isn't in the free tier: "… free_tier_requests, limit: 0, model: gemini-4-carbon".
_NOT_ON_THE_FREE_TIER = re.compile(r"free_tier\w*, limit: 0\b")


def causes(error: BaseException) -> Iterator[BaseException]:
    """The error and what caused it: LangChain re-raises the SDKs' errors as its own."""
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = current.__cause__ or current.__context__


def status_of(error: BaseException) -> int | None:
    """The HTTP status of an SDK's error. An error in the middle of a stream has none, but OpenRouter
    gives the status it would have had as the error's `code`."""
    response: Any = getattr(error, "response", None)
    for found in (getattr(error, "status_code", None), getattr(response, "status_code", None)):
        if isinstance(found, int):
            return found
    code = str(getattr(error, "code", None) or "")
    return int(code) if re.fullmatch(r"[45]\d\d", code) else None


def cant_use_tools(said: str) -> bool:
    return any(phrase in said.lower() for phrase in _NO_TOOLS)


def too_many_tools(said: str) -> bool:
    return any(phrase in said.lower() for phrase in _TOO_MANY_TOOLS)


def takes_no_more_at_once(status: int | None, said: str) -> bool:
    """Refused for its size, not its length (Groq's "too large" names its per-minute token limit)."""
    return status == 413 or "request too large" in said.lower()


def too_long(said: str) -> bool:
    lowered = said.lower()
    return any(phrase in lowered for phrase in _TOO_LONG) or _GEMINI_TOO_LONG.search(lowered) is not None


def not_on_the_free_tier(said: str) -> bool:
    return _NOT_ON_THE_FREE_TIER.search(said.lower()) is not None


def problem_code(status: int | None, said: str) -> ProblemCode | None:
    """What a provider's refusal means, from its status and its words. None: something else (its own
    trouble, or a request it didn't understand)."""
    lowered = said.lower()
    if status == 402 or any(phrase in lowered for phrase in _NO_CREDIT):
        return "provider_no_credit"  # before the key: OpenRouter's key limit is a 403
    if takes_no_more_at_once(status, said) or too_long(said):
        return "context_too_long"  # before rate limits: Groq's names one
    no_such_model = any(phrase in lowered for phrase in _NO_SUCH_MODEL)
    if no_such_model or too_many_tools(said) or cant_use_tools(said) or not_on_the_free_tier(said):
        return "model_unavailable"  # before the key: OpenAI's "does not have access to model" is a 403
    # A 403 alone isn't the key: a country, an API that's switched off or a restricted key is one too,
    # and only the provider's own words say which.
    if status == 401 or any(phrase in lowered for phrase in _WRONG_KEY):
        return "provider_key_invalid"
    if status == 404:
        return "model_unavailable"
    return "provider_rate_limited" if status == 429 else None
