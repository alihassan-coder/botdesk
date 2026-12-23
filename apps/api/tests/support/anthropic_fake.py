"""The real Claude chat model (`model_providers/anthropic.py`) talking to a fake Anthropic API: tests
see the request BotDesk sends and choose the answer, with no network and no key."""

import json
import uuid
from collections.abc import Callable
from typing import Any

import anthropic
import httpx2
from langchain_core.language_models import BaseChatModel

from src.model_providers import adapter_for

FAKE_KEY = "sk-ant-test-not-real-1234"

AnthropicApi = Callable[[httpx2.Request], httpx2.Response]


def claude_with(api: AnthropicApi, model: str = "claude-sonnet-5-5") -> BaseChatModel:
    """BotDesk's Claude model, its SDK client answered by `api` instead of api.anthropic.com."""
    claude = adapter_for("anthropic").chat_model(model, FAKE_KEY, None)
    claude.__dict__["_async_client"] = anthropic.AsyncClient(
        api_key=FAKE_KEY, http_client=anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(api))
    )
    return claude


def sent_body(request: httpx2.Request) -> dict[str, Any]:
    body: dict[str, Any] = json.loads(request.content)
    return body


def claude_message(text: str, usage: dict[str, int] | None = None) -> httpx2.Response:
    """Anthropic's whole answer at once (a call that doesn't stream)."""
    return httpx2.Response(
        200,
        json={
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": "claude-sonnet-5-5",
            "content": [{"type": "text", "text": text}],
            "stop_reason": "end_turn",
            "stop_sequence": None,
            "usage": usage or {"input_tokens": 10, "output_tokens": 5},
        },
    )


def claude_stream(
    text: str, usage: dict[str, int] | None = None, *, call: tuple[str, dict[str, Any]] | None = None
) -> httpx2.Response:
    """Anthropic's answer as server-sent events, the way a run reads it. As the real API does, the
    last `message_delta` repeats the whole usage (cumulative counts, cache reads and writes too):
    that is the one LangChain reports. With `call`, it thinks first and ends with that tool call."""
    prompt_usage = usage or {"input_tokens": 10}
    blocks: list[tuple[dict[str, Any], dict[str, Any]]] = [
        ({"type": "text", "text": ""}, {"type": "text_delta", "text": text})
    ]
    if call:
        name, args = call
        use = {"type": "tool_use", "id": f"toolu_{uuid.uuid4().hex[:12]}", "name": name, "input": {}}
        blocks.insert(
            0, ({"type": "thinking", "thinking": "", "signature": ""}, {"type": "signature_delta", "signature": "c2Vh"})
        )
        blocks.append((use, {"type": "input_json_delta", "partial_json": json.dumps(args)}))
    events: list[tuple[str, dict[str, Any]]] = [
        (
            "message_start",
            {
                "type": "message_start",
                "message": {
                    "id": "msg_1",
                    "type": "message",
                    "role": "assistant",
                    "model": "claude-sonnet-5-5",
                    "content": [],
                    "stop_reason": None,
                    "stop_sequence": None,
                    "usage": {**prompt_usage, "output_tokens": 1},
                },
            },
        ),
        *(
            event
            for index, (block, delta) in enumerate(blocks)
            for event in (
                ("content_block_start", {"type": "content_block_start", "index": index, "content_block": block}),
                ("content_block_delta", {"type": "content_block_delta", "index": index, "delta": delta}),
                ("content_block_stop", {"type": "content_block_stop", "index": index}),
            )
        ),
        (
            "message_delta",
            {
                "type": "message_delta",
                "delta": {"stop_reason": "tool_use" if call else "end_turn", "stop_sequence": None},
                "usage": {**prompt_usage, "output_tokens": 5},
            },
        ),
        ("message_stop", {"type": "message_stop"}),
    ]
    body = "".join(f"event: {name}\ndata: {json.dumps(data)}\n\n" for name, data in events)
    return httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=body.encode())
