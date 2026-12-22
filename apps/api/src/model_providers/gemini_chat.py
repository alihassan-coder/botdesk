"""Gemini's chat model: LangChain's `ChatOpenAI` that also carries Gemini's thought signatures.

Gemini 3 and later put a signature on the tool calls they make, and refuse the next step (400) when
it doesn't come back with the call (https://docs.cloud.google.com/vertex-ai/generative-ai/docs/thought-signatures).
In the OpenAI format it sits in the call's `extra_content.google.thought_signature`, which `ChatOpenAI`
drops: without this class a Gemini bot fails right after its first tool.
"""

import re
from typing import Any

from langchain_core.language_models import LanguageModelInput
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGenerationChunk
from langchain_openai import ChatOpenAI

# Where a message keeps its calls' signatures ({tool call id: signature}); saved with the run's turns.
SIGNATURES = "gemini_thought_signatures"

# Google's own stand-in for a call Gemini didn't make (another model started this run).
NOT_GEMINIS_CALL = "skip_thought_signature_validator"

_SIGNS_CALLS = re.compile(r"^gemini-(?:[3-9]|\d{2,}|[a-z])")  # gemini-3.8-flash, gemini-4-…, gemini-helium


def _signature(call: dict[str, Any]) -> str | None:
    signature = ((call.get("extra_content") or {}).get("google") or {}).get("thought_signature")
    return str(signature) if signature else None


class GeminiChat(ChatOpenAI):
    def _convert_chunk_to_generation_chunk(
        self, chunk: dict[str, Any], default_chunk_class: type, base_generation_info: dict[str, Any] | None
    ) -> ChatGenerationChunk | None:
        generation = super()._convert_chunk_to_generation_chunk(chunk, default_chunk_class, base_generation_info)
        choices = chunk.get("choices") or []
        calls = ((choices[0].get("delta") or {}).get("tool_calls") or []) if choices else []
        signatures = {call["id"]: signed for call in calls if call.get("id") and (signed := _signature(call))}
        if generation is not None and signatures:
            generation.message.additional_kwargs[SIGNATURES] = signatures
        return generation

    def _get_request_payload(
        self, input_: LanguageModelInput, *, stop: list[str] | None = None, **kwargs: Any
    ) -> dict[str, Any]:
        payload: dict[str, Any] = super()._get_request_payload(input_, stop=stop, **kwargs)
        messages = self._convert_input(input_).to_messages()
        for message, sent in zip(messages, payload["messages"], strict=True):
            if isinstance(message, AIMessage) and sent.get("tool_calls"):
                self._sign(sent["tool_calls"], message.additional_kwargs.get(SIGNATURES) or {})
        return payload

    def _sign(self, calls: list[dict[str, Any]], signatures: dict[str, str]) -> None:
        """Gemini signs the first of the calls it makes together, so that one must have a signature."""
        if not signatures and _SIGNS_CALLS.match(self.model_name):
            signatures = {calls[0]["id"]: NOT_GEMINIS_CALL}
        for call in calls:
            if signature := signatures.get(call["id"]):
                call["extra_content"] = {"google": {"thought_signature": signature}}
