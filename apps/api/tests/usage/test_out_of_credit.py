"""An AI account with nothing left, as OpenAI's own SDK reports it: the reason is in the error's code,
not in its words, so an error made by hand in a test doesn't show whether we read it."""

from typing import Any

import httpx
import openai
import pytest

from src.model_providers import adapter_for
from src.runtime.chat_model import describe_model_error


async def test_people_are_told_to_add_credit_not_to_wait() -> None:
    error: dict[str, Any] = {
        "message": "You exceeded your current quota, please check your plan and billing details.",
        "type": "insufficient_quota",
        "code": "insufficient_quota",
    }
    out_of_credit = httpx.MockTransport(
        lambda _: httpx.Response(429, json={"error": error}, headers={"retry-after-ms": "1"})
    )
    model = adapter_for("openai").chat_model("gpt-6-sol", "test-openai-not-real-1234", None, transport=out_of_credit)
    with pytest.raises(openai.RateLimitError) as raised:
        await model.ainvoke("Hello")
    assert "out of credit" in describe_model_error(raised.value)
