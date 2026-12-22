"""Gemini 3 and later sign their tool calls and refuse the next step without the signature. The
signature must survive the whole way: streamed answer, the run's saved turns, the next request."""

import json
from typing import Any

import httpx
import pytest
from langchain_core.messages import (
    AIMessage,
    HumanMessage,
    ToolMessage,
    message_chunk_to_message,
    message_to_dict,
    messages_from_dict,
)
from langchain_openai import ChatOpenAI

from src.model_providers import adapter_for

TOOL = {"type": "function", "function": {"name": "find", "parameters": {"type": "object", "properties": {}}}}


def _gemini(model: str = "gemini-helium", transport: httpx.AsyncBaseTransport | None = None) -> ChatOpenAI:
    chat = adapter_for("gemini").chat_model(model, "test-gemini-key-not-real-1234", None, transport=transport)
    assert isinstance(chat, ChatOpenAI)
    return chat


def _signature(call: dict[str, Any]) -> str | None:
    return call.get("extra_content", {}).get("google", {}).get("thought_signature")


def _event(delta: dict[str, Any], finish: str | None = None) -> str:
    chunk = {
        "id": "1",
        "object": "chat.completion.chunk",
        "created": 1,
        "model": "gemini-helium",
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }
    return f"data: {json.dumps(chunk)}\n\n"


async def test_a_streamed_calls_signature_goes_back_with_the_next_request() -> None:
    call = {
        "index": 0,
        "id": "call-1",
        "type": "function",
        "function": {"name": "find", "arguments": "{}"},
        "extra_content": {"google": {"thought_signature": "sig-A"}},
    }
    second = {"index": 1, "id": "call-2", "type": "function", "function": {"name": "find", "arguments": "{}"}}
    stream = _event({"role": "assistant", "tool_calls": [call, second]}) + _event({}, "tool_calls") + "data: [DONE]\n\n"
    transport = httpx.MockTransport(
        lambda _request: httpx.Response(200, text=stream, headers={"content-type": "text/event-stream"})
    )
    answer = None
    async for chunk in _gemini(transport=transport).bind_tools([TOOL]).astream("Find it"):
        answer = chunk if answer is None else answer + chunk
    assert answer is not None

    saved = json.loads(json.dumps(message_to_dict(message_chunk_to_message(answer))))  # as a run's turns are
    turns = [HumanMessage("Find it"), *messages_from_dict([saved]), ToolMessage("found", tool_call_id="call-1")]
    calls = _gemini()._get_request_payload(turns)["messages"][1]["tool_calls"]
    assert [_signature(call) for call in calls] == ["sig-A", None]


@pytest.mark.parametrize(
    ("model", "expected"),
    [("gemini-3.8-flash", "skip_thought_signature_validator"), ("gemini-2.5-flash-lite", None)],
)
def test_a_call_another_model_made_is_marked_as_such(model: str, expected: str | None) -> None:
    """The backup took over mid-run: its history has calls Gemini never signed."""
    turns = [
        HumanMessage("Find it"),
        AIMessage("", tool_calls=[{"id": "a", "name": "find", "args": {}}, {"id": "b", "name": "find", "args": {}}]),
        ToolMessage("found", tool_call_id="a"),
    ]
    calls = _gemini(model)._get_request_payload(turns)["messages"][1]["tool_calls"]
    assert [_signature(call) for call in calls] == [expected, None]


def test_only_openai_itself_may_be_asked_through_its_responses_api() -> None:
    """LangChain moves models with OpenAI-like names there by itself; other servers may not have it."""
    for kind in ("openrouter", "groq", "gemini"):
        chat = adapter_for(kind).chat_model("openai/gpt-5.3-codex", "test-key-not-real-1234", None)  # type: ignore[arg-type]
        assert isinstance(chat, ChatOpenAI)
        assert chat._use_responses_api({"tools": [TOOL]}) is False
