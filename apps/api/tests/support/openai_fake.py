"""A fake OpenAI-style chat endpoint (Gemini, OpenRouter, Groq and OpenAI all speak it): the real
chat model talks to it over a fake transport, so a test sees the request exactly as it is sent and
answers with server-sent events, with no network and no key."""

import json
from collections.abc import Sequence
from typing import Any

import httpx
from langchain_core.language_models import BaseChatModel

from src.model_providers import ProviderKind, adapter_for

FAKE_KEY = "test-provider-key-not-real-1234"


class FakeChatApi:
    """Answers each chat request with the next of `answers` (each a list of deltas, or a whole response,
    like a refusal), and keeps what was sent."""

    def __init__(self, *answers: Sequence[dict[str, Any]] | httpx.Response) -> None:
        self.answers = list(answers)
        self.sent: list[dict[str, Any]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.sent.append(json.loads(request.content))
        answer = self.answers[len(self.sent) - 1]
        return answer if isinstance(answer, httpx.Response) else chat_stream(answer)

    def model(self, kind: ProviderKind, model: str) -> BaseChatModel:
        return adapter_for(kind).chat_model(model, FAKE_KEY, None, transport=httpx.MockTransport(self))


def chat_stream(deltas: Sequence[dict[str, Any]], usage: dict[str, Any] | None = None) -> httpx.Response:
    """`choices[0].delta` values as a Chat Completions stream."""
    common = {"id": "chatcmpl-1", "object": "chat.completion.chunk", "created": 1, "model": "fake"}
    finish = "tool_calls" if any(delta.get("tool_calls") for delta in deltas) else "stop"
    chunks: list[dict[str, Any]] = [
        {**common, "choices": [{"index": 0, "delta": {"role": "assistant", **delta}, "finish_reason": None}]}
        for delta in deltas
    ]
    chunks.append({**common, "choices": [{"index": 0, "delta": {}, "finish_reason": finish}]})
    used = usage or {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
    chunks.append({**common, "choices": [], "usage": used})
    body = "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks) + "data: [DONE]\n\n"
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body.encode())
