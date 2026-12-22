"""What a provider's model sends with its tool calls and wants back with their results: Gemini's
thought signature (Gemini 3 and later answer 400 without it) and OpenRouter's `reasoning_details`.
The answers have the shape of Google's and OpenRouter's docs."""

import json
from typing import Any

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    BaseMessage,
    HumanMessage,
    ToolMessage,
    message_chunk_to_message,
    message_to_dict,
    messages_from_dict,
)

from src.model_providers.openai_chat import SIGNATURE_FROM_ELSEWHERE
from tests.support.openai_fake import FakeChatApi

WEATHER = {
    "type": "function",
    "function": {
        "name": "get_weather",
        "description": "The weather in a city.",
        "parameters": {"type": "object", "properties": {"city": {"type": "string"}}},
    },
}


def _gemini_call(call_id: str, city: str, signature: str | None = None, index: int = 0) -> dict[str, Any]:
    call: dict[str, Any] = {
        "index": index,
        "id": call_id,
        "type": "function",
        "function": {"name": "get_weather", "arguments": json.dumps({"city": city})},
    }
    if signature:
        call["extra_content"] = {"google": {"thought_signature": signature}}
    return {"tool_calls": [call]}


async def _ask(model: BaseChatModel, messages: list[BaseMessage]) -> AIMessage:
    """One model step as a run makes it: streamed, then saved in a checkpoint and read back."""
    whole: AIMessageChunk | None = None
    async for chunk in model.bind_tools([WEATHER]).astream(messages):
        assert isinstance(chunk, AIMessageChunk)
        whole = chunk if whole is None else whole + chunk
    assert whole is not None
    saved = json.loads(json.dumps(message_to_dict(message_chunk_to_message(whole))))
    read_back = messages_from_dict([saved])[0]
    assert isinstance(read_back, AIMessage)
    return read_back


def _results(answer: AIMessage) -> list[BaseMessage]:
    return [ToolMessage(content="15C", tool_call_id=call["id"], name=call["name"]) for call in answer.tool_calls]


def _signatures(request: dict[str, Any]) -> list[Any]:
    """Each sent tool call's signature, in order (None: sent without one)."""
    calls = [call for message in request["messages"] for call in message.get("tool_calls") or []]
    return [(call.get("extra_content") or {}).get("google", {}).get("thought_signature") for call in calls]


async def test_gemini_gets_its_signatures_back_with_every_step() -> None:
    api = FakeChatApi(
        [_gemini_call("call-1", "Paris", "SIG-A"), _gemini_call("call-2", "London", index=1)],
        [_gemini_call("call-3", "Rome", "SIG-B")],
        [{"content": "Take a coat."}],
    )
    gemini = api.model("gemini", "gemini-3-flash-preview")
    turns: list[BaseMessage] = [HumanMessage(content="What should I wear?")]
    for _ in range(2):
        answer = await _ask(gemini, turns)
        turns += [answer, *_results(answer)]
    assert (await _ask(gemini, turns)).text == "Take a coat."

    assert _signatures(api.sent[1]) == ["SIG-A", None]  # only a step's first call carries one
    assert _signatures(api.sent[2]) == ["SIG-A", None, "SIG-B"]
    sent_call = api.sent[1]["messages"][1]["tool_calls"][0]
    assert sent_call["function"] == {"name": "get_weather", "arguments": '{"city": "Paris"}'}


async def test_parallel_calls_numbered_alike_keep_their_own_signature() -> None:
    """Gemini's OpenAI endpoint has numbered every parallel call 0."""
    api = FakeChatApi(
        [_gemini_call("call-1", "Paris", "SIG-A"), _gemini_call("call-2", "London")], [{"content": "Done."}]
    )
    gemini = api.model("gemini", "gemini-3-flash-preview")
    question = HumanMessage(content="Paris and London?")
    answer = await _ask(gemini, [question])
    assert [call["args"]["city"] for call in answer.tool_calls] == ["Paris", "London"]
    await _ask(gemini, [question, answer, *_results(answer)])
    assert _signatures(api.sent[1]) == ["SIG-A", None]


CALL_FROM_ELSEWHERE = AIMessage(
    content=[{"type": "text", "text": "Looking."}],
    tool_calls=[
        {"name": "get_weather", "args": {"city": "Paris"}, "id": "toolu_1"},
        {"name": "get_weather", "args": {"city": "London"}, "id": "toolu_2"},
    ],
)


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("gemini-3-pro-preview", [SIGNATURE_FROM_ELSEWHERE, None]),
        ("gemini-4-flash", [SIGNATURE_FROM_ELSEWHERE, None]),
        ("gemini-flash-latest", [SIGNATURE_FROM_ELSEWHERE, None]),
        ("gemini-2.5-flash", [None, None]),  # doesn't check signatures
        ("gemma-3-27b-it", [None, None]),
    ],
)
async def test_gemini_can_take_over_a_run_another_model_started(model: str, expected: list[str | None]) -> None:
    """As the backup model: the calls so far have no signature, so they carry the one Google gives
    for calls Gemini didn't make itself."""
    api = FakeChatApi([{"content": "Done."}])
    turns = [HumanMessage(content="Hi"), CALL_FROM_ELSEWHERE, *_results(CALL_FROM_ELSEWHERE)]
    await _ask(api.model("gemini", model), turns)
    assert _signatures(api.sent[0]) == expected


async def test_another_provider_never_sees_geminis_signature() -> None:
    gemini_api = FakeChatApi([_gemini_call("call-1", "Paris", "SIG-A")])
    question = HumanMessage(content="Paris?")
    answer = await _ask(gemini_api.model("gemini", "gemini-3-flash-preview"), [question])
    groq_api = FakeChatApi([{"content": "Done."}])
    await _ask(groq_api.model("groq", "llama-3.3-70b-versatile"), [question, answer, *_results(answer)])
    assert "SIG-A" not in json.dumps(groq_api.sent[0])


THINKING: list[dict[str, Any]] = [
    {
        "content": "",
        "reasoning_details": [
            {"type": "reasoning.text", "text": "Paris ", "format": "google-gemini-v1", "index": 0},
        ],
    },
    {
        "content": "",
        "reasoning_details": [
            {"type": "reasoning.text", "text": "first.", "format": "google-gemini-v1", "index": 0},
            {
                "type": "reasoning.encrypted",
                "data": "SIG-A",
                "id": "call-1",
                "format": "google-gemini-v1",
                "index": 1,
            },
        ],
    },
]
THOUGHT = [
    {"type": "reasoning.text", "text": "Paris first.", "format": "google-gemini-v1", "index": 0},
    {"type": "reasoning.encrypted", "data": "SIG-A", "id": "call-1", "format": "google-gemini-v1", "index": 1},
]


async def test_openrouter_gets_the_reasoning_back_that_came_with_the_calls() -> None:
    api = FakeChatApi([*THINKING, _gemini_call("call-1", "Paris")], [{"content": "Done."}])
    model = api.model("openrouter", "google/gemini-3-flash-preview")
    question = HumanMessage(content="Paris?")
    answer = await _ask(model, [question])
    await _ask(model, [question, answer, *_results(answer)])
    assert api.sent[1]["messages"][1]["reasoning_details"] == THOUGHT


async def test_openrouter_reasoning_stays_with_the_model_that_thought_it() -> None:
    """The backup model reads the calls and results, not another model's private thoughts."""
    api = FakeChatApi([*THINKING, _gemini_call("call-1", "Paris")], [{"content": "Done."}])
    question = HumanMessage(content="Paris?")
    answer = await _ask(api.model("openrouter", "google/gemini-3-flash-preview"), [question])
    await _ask(api.model("openrouter", "openai/gpt-oss-120b"), [question, answer, *_results(answer)])
    assert "reasoning_details" not in api.sent[1]["messages"][1]


async def test_a_whole_answer_keeps_the_signature_too() -> None:
    """Calls that don't stream."""
    import httpx

    from src.model_providers import adapter_for

    sent: list[dict[str, Any]] = []

    def api(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        call = {**_gemini_call("call-1", "Paris", "SIG-A")["tool_calls"][0]}
        call.pop("index")
        message = {"role": "assistant", "content": None, "tool_calls": [call]}
        choice = {"index": 0, "message": message, "finish_reason": "tool_calls"}
        return httpx.Response(
            200, json={"id": "1", "object": "chat.completion", "created": 1, "model": "g", "choices": [choice]}
        )

    gemini = adapter_for("gemini").chat_model(
        "gemini-3-flash-preview", "test-gemini-key-not-real-1234", None, transport=httpx.MockTransport(api)
    )
    question = HumanMessage(content="Paris?")
    answer = await gemini.ainvoke([question])
    assert isinstance(answer, AIMessage)
    await gemini.ainvoke([question, answer, *_results(answer)])
    assert _signatures(sent[1]) == ["SIG-A"]
