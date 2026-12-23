"""A failed model call ends the run with a code (`errorCode`) the web turns into the right button. The
messages are the providers' own, from their error pages."""

from typing import Any

import httpx
import pytest

from src.model_providers.problems import problem_code
from src.runtime.chat_model import describe_model_error, model_error_code, passes_by_itself, provider_unavailable


class ProviderSaid(Exception):
    def __init__(self, status_code: int | None, message: str, body: Any = None, code: Any = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.body = body
        self.code = code


@pytest.mark.parametrize(
    ("status", "said", "code"),
    [
        # A wrong key
        (401, "Error code: 401 - invalid x-api-key", "provider_key_invalid"),
        (400, "API key not valid. Please pass a valid API key.", "provider_key_invalid"),  # Gemini
        (403, "Your API key was reported as leaked. Please use another API key.", "provider_key_invalid"),
        # Nothing left to spend
        (400, "Your credit balance is too low to access the Anthropic API.", "provider_no_credit"),
        (429, "{'type': 'insufficient_quota', 'code': 'credit_balance_exhausted'}", "provider_no_credit"),
        (429, "{'code': 'project_spend_limit_exceeded'}", "provider_no_credit"),
        (402, "Insufficient credits. Add more using https://openrouter.ai/settings/credits", "provider_no_credit"),
        (403, "Key limit exceeded (monthly limit).", "provider_no_credit"),  # OpenRouter
        (400, "{'code': 'blocked_api_access'}", "provider_no_credit"),  # Groq's spend limit
        # Too much at once
        (429, "Rate limit reached for model `openai/gpt-oss-120b` on tokens per minute", "provider_rate_limited"),
        (429, "You exceeded your current quota. Please retry in 25.4s.", "provider_rate_limited"),  # Gemini
        # The model
        (404, "model: claude-sonnet-4-5", "model_unavailable"),
        (400, "The model `llama3-70b` has been decommissioned", "model_unavailable"),
        (400, "nope/nothing is not a valid model ID", "model_unavailable"),  # OpenRouter
        (403, "Project `proj_1` does not have access to model `gpt-6.2-sol`", "model_unavailable"),
        (404, "No endpoints found that support tool use.", "model_unavailable"),
        (
            429,
            "Quota exceeded for metric: generate_content_free_tier_requests, limit: 0, model: gemini-4-carbon",
            "model_unavailable",
        ),
        # The chat
        (400, "prompt is too long: 230000 tokens > 200000 maximum", "context_too_long"),
        (413, "Request too large for model on tokens per minute (TPM): Limit 8000", "context_too_long"),
        # Nothing a button fixes
        (500, "Internal server error", None),
        (400, "Invalid schema for function 'notion_search'", None),
    ],
)
def test_what_providers_say_becomes_a_code(status: int, said: str, code: str | None) -> None:
    assert problem_code(status, said) == code
    assert model_error_code(ProviderSaid(status, said)) == code


def test_a_403_keeps_the_providers_own_words_and_a_backup_answers() -> None:
    disabled = "Generative Language API has not been used in project 123 before or it is disabled."
    error = ProviderSaid(403, disabled)
    assert model_error_code(error) is None
    assert describe_model_error(error) == f"The model couldn't reply: {disabled}"
    assert provider_unavailable(error)


def test_an_error_in_the_middle_of_a_stream_keeps_its_code() -> None:
    """OpenRouter has already answered 200 when it runs out of credit: no status, only the error's code."""
    assert model_error_code(ProviderSaid(None, "Provider returned error", code=402)) == "provider_no_credit"


def test_a_wrapped_error_keeps_its_code() -> None:
    try:
        raise RuntimeError("LangChain's own error") from ProviderSaid(429, "Too many requests")
    except RuntimeError as error:
        assert model_error_code(error) == "provider_rate_limited"
        assert "rate limit" in describe_model_error(error)


def test_the_sentence_names_the_provider_and_what_to_do() -> None:
    no_credit = describe_model_error(ProviderSaid(402, "Payment required"), who="OpenRouter")
    assert no_credit.startswith("OpenRouter says this API key is out of credit")
    free_plan = describe_model_error(ProviderSaid(429, "generate_content_free_tier_requests, limit: 0, model: x"))
    assert free_plan.startswith("This model isn't part of the provider's free plan. Pick another model")


def test_people_read_the_providers_words_not_its_json() -> None:
    body = {"message": "Unsupported parameter: 'foo'", "type": "invalid_request_error"}
    error = ProviderSaid(400, f"Error code: 400 - {{'error': {body}}}", body=body)
    assert describe_model_error(error) == "The model couldn't reply: Unsupported parameter: 'foo'"


def test_a_backup_answers_when_the_account_is_empty_whatever_the_status() -> None:
    assert provider_unavailable(ProviderSaid(400, "Your credit balance is too low"))
    assert provider_unavailable(ProviderSaid(402, "Payment required"))
    assert provider_unavailable(ProviderSaid(400, "API key not valid"))
    assert not provider_unavailable(ProviderSaid(400, "prompt is too long: 9 tokens > 8 maximum"))
    assert not provider_unavailable(ProviderSaid(400, "Invalid schema for function 'x'"))


@pytest.mark.parametrize(
    ("error", "passes"),
    [
        (ProviderSaid(429, "Too many requests"), True),
        (ProviderSaid(529, "Overloaded"), True),
        (ProviderSaid(500, "Internal server error"), True),
        (httpx.ReadError("the connection dropped in the middle"), True),
        (ProviderSaid(404, "model: claude-haiku-5-5"), False),
        (ProviderSaid(401, "invalid x-api-key"), False),
        (ProviderSaid(403, "Not available in your country"), False),
        (ProviderSaid(429, "{'type': 'insufficient_quota'}"), False),
        (ProviderSaid(400, "Invalid schema for function 'x'"), False),
        (ProviderSaid(413, "Request too large for model on tokens per minute"), False),
    ],
)
def test_only_a_brief_trouble_is_worth_asking_the_same_model_again(error: Exception, passes: bool) -> None:
    assert passes_by_itself(error) == passes
    wrapped = RuntimeError("LangChain's own error")
    wrapped.__cause__ = error
    assert passes_by_itself(wrapped) == passes
