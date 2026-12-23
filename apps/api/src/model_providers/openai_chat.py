"""Chat models for OpenAI, and for providers that speak its API but send more than OpenAI does.

A model that thinks before calling a tool sends its thinking along, sealed, and wants it back
unchanged with the tool's result. LangChain's `ChatOpenAI` reads only OpenAI's own fields, so it
drops these. The models here keep them on the answer (in `additional_kwargs`, which a run saves with
its turns) and put them back in the next request.

Kept apart from `openai_compatible.py` because the OpenAI SDK takes seconds to import: it loads the
first time a run talks to one of these models, not when the API starts.
"""

import hashlib
import json
import re
from collections.abc import AsyncIterator, Iterable, Iterator, Mapping, Sequence
from typing import Any

import openai
from langchain_core.language_models import LanguageModelInput
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage
from langchain_core.outputs import ChatGenerationChunk, ChatResult
from langchain_openai import ChatOpenAI

from src.model_providers.prompt_cache import CACHE_CONTROL, cache_key, has_cache_points, with_cache_control

# Google's signature for a call Gemini didn't make itself, such as one from the model this run
# started with: https://ai.google.dev/gemini-api/docs/thought-signatures (FAQ 1).
SIGNATURE_FROM_ELSEWHERE = "skip_thought_signature_validator"
_NO_SIGNATURE_NEEDED = re.compile(r"gemini-(?:1|2)(?:[.-]|$)")


class OpenAIChat(ChatOpenAI):
    """OpenAI itself. A bot's calls carry one key, so they reach the machine that still holds its prompt."""

    def _get_request_payload(
        self, input_: LanguageModelInput, *, stop: list[str] | None = None, **kwargs: Any
    ) -> dict[str, Any]:
        messages = self._convert_input(input_).to_messages()
        if has_cache_points(messages):
            kwargs = {"prompt_cache_key": cache_key(messages), **kwargs}
        payload: dict[str, Any] = super()._get_request_payload(messages, stop=stop, **kwargs)
        return payload


class _KeepsReasoning(ChatOpenAI):
    """`ChatOpenAI` that keeps what `_kept` picks from an answer, under `_kept_as`, and lets
    `_put_back` add it to that answer when it's sent again."""

    _kept_as: str = ""

    def _kept(self, message: Mapping[str, Any]) -> list[dict[str, Any]]:
        """What to keep from an answer, or from one piece of a streamed one. Entries have no
        `index` at the top, so LangChain lines the pieces up without joining their strings."""
        raise NotImplementedError

    def _put_back(self, kept: list[dict[str, Any]], sent: dict[str, Any]) -> None:
        """Add what was kept to `sent`, the same answer as the next request carries it."""
        raise NotImplementedError

    def _convert_chunk_to_generation_chunk(
        self, chunk: dict[str, Any], default_chunk_class: type, base_generation_info: dict[str, Any] | None
    ) -> ChatGenerationChunk | None:
        generation = super()._convert_chunk_to_generation_chunk(chunk, default_chunk_class, base_generation_info)
        choices = chunk.get("choices") or []
        kept = self._kept(choices[0].get("delta") or {}) if choices else []
        if kept and generation and isinstance(generation.message, AIMessageChunk):
            generation.message.additional_kwargs[self._kept_as] = kept
        return generation

    def _create_chat_result(
        self, response: dict[str, Any] | openai.BaseModel, generation_info: dict[str, Any] | None = None
    ) -> ChatResult:
        result = super()._create_chat_result(response, generation_info)
        whole = response if isinstance(response, dict) else response.model_dump(warnings=False)
        for generation, choice in zip(result.generations, whole.get("choices") or [], strict=False):
            if kept := self._kept(choice.get("message") or {}):
                generation.message.additional_kwargs[self._kept_as] = kept
        return result

    def _get_request_payload(
        self, input_: LanguageModelInput, *, stop: list[str] | None = None, **kwargs: Any
    ) -> dict[str, Any]:
        messages = self._convert_input(input_).to_messages()
        payload: dict[str, Any] = super()._get_request_payload(messages, stop=stop, **kwargs)
        for message, sent in zip(messages, payload.get("messages", []), strict=False):
            if isinstance(message, AIMessage):
                self._put_back(message.additional_kwargs.get(self._kept_as) or [], sent)
        return payload


class GeminiChat(_KeepsReasoning):
    """Gemini signs the first tool call of each step (`extra_content.google.thought_signature`), and
    from Gemini 3 on refuses the next request (400) when a signature is missing."""

    _kept_as: str = "gemini_signatures"

    def _kept(self, message: Mapping[str, Any]) -> list[dict[str, Any]]:
        return [
            {"id": call.get("id"), "extra_content": call["extra_content"]}
            for call in message.get("tool_calls") or []
            if call.get("extra_content")
        ]

    def _put_back(self, kept: list[dict[str, Any]], sent: dict[str, Any]) -> None:
        calls = sent.get("tool_calls") or []
        by_id = {entry["id"]: entry["extra_content"] for entry in kept}
        for call in calls:
            if extra := by_id.get(call.get("id")):
                call["extra_content"] = extra
        if calls and "extra_content" not in calls[0] and self._checks_signatures():
            calls[0]["extra_content"] = {"google": {"thought_signature": SIGNATURE_FROM_ELSEWHERE}}

    def _checks_signatures(self) -> bool:
        return self.model_name.startswith("gemini") and not _NO_SIGNATURE_NEEDED.match(self.model_name)


class OpenRouterChat(_KeepsReasoning):
    """OpenRouter sends any model's thinking as `reasoning_details` and wants it back unchanged with
    tool results; its Gemini models refuse the request without it.
    https://openrouter.ai/docs/guides/best-practices/reasoning-tokens

    Claude is the other way round: its thinking is sealed to the very tools and messages it was written after,
    and it refuses the request when one of them changed since (`anthropic.py`). OpenRouter has no word for
    "then leave it out", so that's done here: each answer that streams in keeps a hash of what it was asked."""

    _kept_as: str = "openrouter_reasoning"

    @property
    def _is_claude(self) -> bool:
        return self.model_name.startswith("anthropic/")

    def _kept(self, message: Mapping[str, Any]) -> list[dict[str, Any]]:
        return [{"model": self.model_name, "detail": detail} for detail in message.get("reasoning_details") or []]

    def _put_back(self, kept: list[dict[str, Any]], sent: dict[str, Any]) -> None:
        # Only to the model that thought it: another one can't open it.
        if details := _joined(entry["detail"] for entry in kept if entry["model"] == self.model_name):
            sent["reasoning_details"] = details

    async def _astream(
        self, messages: list[BaseMessage], stop: list[str] | None = None, *args: Any, **kwargs: Any
    ) -> AsyncIterator[ChatGenerationChunk]:
        asked = ""
        if self._is_claude:
            payload = self._get_request_payload(messages, stop=stop, **kwargs)
            *_, asked = _hashes(payload.get("tools"), payload["messages"])
        async for chunk in super()._astream(messages, stop, *args, **kwargs):
            for entry in chunk.message.additional_kwargs.get(self._kept_as, []):
                entry["asked"] = asked
            yield chunk

    def _leave_out_what_no_longer_fits(self, messages: Sequence[BaseMessage], payload: dict[str, Any]) -> None:
        before = _hashes(payload.get("tools"), payload["messages"])
        for message, sent, asked in zip(messages, payload["messages"], before, strict=False):
            kept = message.additional_kwargs.get(self._kept_as) or []
            if any(entry.get("asked") != asked for entry in kept):
                sent.pop("reasoning_details", None)

    def _get_request_payload(
        self, input_: LanguageModelInput, *, stop: list[str] | None = None, **kwargs: Any
    ) -> dict[str, Any]:
        """Claude keeps a prompt only when asked, here too (on instructions and people's messages); the other
        models do it by themselves."""
        messages = self._convert_input(input_).to_messages()
        keep = self._is_claude and has_cache_points(messages)
        if keep:
            messages = with_cache_control(messages, on_replies=False)
        payload = super()._get_request_payload(messages, stop=stop, **kwargs)
        if self._is_claude:
            self._leave_out_what_no_longer_fits(messages, payload)
        if keep:  # not a field of OpenAI's, so its client takes it apart from the others
            payload["extra_body"] = {"cache_control": dict(CACHE_CONTROL), **(payload.get("extra_body") or {})}
        return payload


def _hashes(tools: Any, messages: Iterable[dict[str, Any]]) -> Iterator[str]:
    """What stands before each of `messages`, the tools first, as a hash; and last, one of it all. Each message is
    read only after its hash was given out, so whoever asks may still change it."""
    seen = hashlib.sha256(json.dumps(tools, sort_keys=True).encode())
    for message in messages:
        yield seen.hexdigest()
        seen.update(json.dumps(message, sort_keys=True).encode())
    yield seen.hexdigest()


def _joined(pieces: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Streamed reasoning made whole: pieces of one text in a row become one entry, the rest stay."""
    whole: list[dict[str, Any]] = []
    for piece in pieces:
        last = whole[-1] if whole else {}
        key = {"reasoning.text": "text", "reasoning.summary": "summary"}.get(str(piece.get("type")))
        same = last.get("type") == piece.get("type") and last.get("index") == piece.get("index")
        if key and same:
            added = {name: value for name, value in piece.items() if value is not None}
            whole[-1] = {**last, **added, key: (last.get(key) or "") + (piece.get(key) or "")}
        else:
            whole.append(dict(piece))
    return whole
