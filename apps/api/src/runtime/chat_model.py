"""Pick the chat model for a bot: `ModelResolver` turns a bot's "provider:model" into a LangChain
chat model, using (in this order) the organization's key for that provider, the server's
environment key, or a stand-in model. Keys are decrypted only here, right before the run uses them.

With no key for the provider, the bot gets the stand-in model, so the whole flow (runs,
streaming, tools, approvals) works offline and in tests. The stand-in is deterministic:

- a person's message containing `/tool demo.create_note title="Plan" body=Ship` makes it call
  that tool (arguments as `key=value`, quoted when they have spaces, or one JSON object);
  another bot's message never does;
- after a tool result, it reports what the tool returned;
- anything else gets a canned reply.
"""

import asyncio
import json
import logging
import math
import re
import shlex
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from langchain_core.callbacks import AsyncCallbackManagerForLLMRun, CallbackManagerForLLMRun
from langchain_core.exceptions import ContextOverflowError
from langchain_core.language_models import BaseChatModel, LanguageModelInput
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage, HumanMessage, ToolMessage
from langchain_core.messages.tool import tool_call_chunk
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from langchain_core.runnables import Runnable
from langchain_core.tools import BaseTool
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.config import Settings
from src.core.database import utcnow
from src.core.errors import AppError
from src.core.secrets import SecretBox
from src.core.url_guard import GuardedTransport, check_base_url
from src.model_providers import BUILT_IN, ModelInfo, Pricing, ProviderError, adapter_for, scrub
from src.runtime.prompt import from_another_bot
from src.services import pricing, provider_service
from src.services.model_catalog import ModelCatalog

logger = logging.getLogger(__name__)

STAND_IN_REPLY = (
    "Hi! I'm a stand-in reply: BotDesk has no API key for {provider} for you yet, so I can't think for real. "
    "An owner or admin can add one in Settings → Models & keys (or add your own under My keys there), "
    "then pick a model for me. "
    "You can still try tools: send `/tool demo.send_email to=sara@acme.dev subject=Hi`."
)
TOOL_COMMAND = "/tool"


def parse_tool_command(text: str) -> tuple[str, dict[str, Any]] | None:
    """`... /tool demo.create_note title="Q3 plan" pinned=true` → ("demo.create_note", {...}).
    Values that read as JSON (numbers, true, null) become those; everything else is a string."""
    _, found, rest = text.partition(TOOL_COMMAND)
    if not found or not rest[:1].isspace():
        return None
    name, _, raw_args = rest.strip().partition(" ")
    if not name:
        return None
    raw_args = raw_args.strip()
    if raw_args.startswith("{"):
        try:
            parsed = json.loads(raw_args)
        except json.JSONDecodeError:
            parsed = None
        return name, parsed if isinstance(parsed, dict) else {}
    try:
        words = shlex.split(raw_args)
    except ValueError:  # an unclosed quote
        words = raw_args.split()
    args: dict[str, Any] = {}
    for word in words:
        key, equals, value = word.partition("=")
        if equals and key:
            args[key] = _value_of(value)
    return name, args


def _value_of(text: str) -> Any:
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        return text
    return value if isinstance(value, int | float | bool) or value is None else text


class StandInModel(BaseChatModel):
    """A fake model that can call tools on command (see the module docstring)."""

    provider: str = "this model"
    # Seconds between words when streaming, so the reply arrives like a real model's (0 in tests).
    word_delay: float = 0.0

    @property
    def _llm_type(self) -> str:
        return "botdesk-stand-in"

    def bind_tools(
        self,
        tools: Sequence[dict[str, Any] | type | Callable[..., Any] | BaseTool],
        *,
        tool_choice: str | None = None,
        **kwargs: Any,
    ) -> Runnable[LanguageModelInput, AIMessage]:
        """It calls whatever `/tool` names; the tool pipeline rejects tools that don't exist."""
        return self

    def _respond(self, messages: list[BaseMessage]) -> tuple[str, dict[str, Any] | None]:
        """The reply text, and the tool call to make (if any)."""
        last = messages[-1] if messages else None
        if isinstance(last, ToolMessage):
            return f"Finished {last.name or 'the tool'}: {last.text}", None
        # Only a person's message can start a tool, never another bot's (it may quote outside text).
        from_a_person = isinstance(last, HumanMessage) and not from_another_bot(last)
        if from_a_person and last is not None and (command := parse_tool_command(last.text)):
            name, args = command
            call = {"name": name.replace(".", "__", 1), "args": args, "id": f"standin_{uuid.uuid4().hex[:16]}"}
            return f"Using {name}.", call
        return STAND_IN_REPLY.format(provider=self.provider), None

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        text, call = self._respond(messages)
        message = AIMessage(content=text, tool_calls=[{**call, "type": "tool_call"}] if call else [])
        return ChatResult(generations=[ChatGeneration(message=message)])

    def _chunks(self, messages: list[BaseMessage]) -> Iterator[ChatGenerationChunk]:
        text, call = self._respond(messages)
        words = text.split(" ")
        for index, word in enumerate(words):
            yield ChatGenerationChunk(message=AIMessageChunk(content=word if index == 0 else " " + word))
        if call:
            chunk = tool_call_chunk(name=call["name"], args=json.dumps(call["args"]), id=call["id"], index=0)
            yield ChatGenerationChunk(message=AIMessageChunk(content="", tool_call_chunks=[chunk]))

    def _stream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> Iterator[ChatGenerationChunk]:
        yield from self._chunks(messages)

    async def _astream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[ChatGenerationChunk]:
        for index, chunk in enumerate(self._chunks(messages)):
            if index and self.word_delay and chunk.message.content:
                await asyncio.sleep(self.word_delay)
            yield chunk


# A real model streams a few words at a time; the stand-in does the same, so the chat shows it.
STAND_IN_WORD_SECONDS = 0.03


def stand_in_model(provider: str, *, word_delay: float = 0.0) -> BaseChatModel:
    return StandInModel(provider=provider or "this model", word_delay=word_delay)


class ModelUnavailable(Exception):
    """The bot's model can't be used (its key can't be read, or its server's address isn't allowed).
    The message is safe to show as the run's error."""


@dataclass(frozen=True)
class ModelPrice:
    """Which model a call uses, as recorded in usage, and its price (None = unknown)."""

    model_id: str  # "provider:model", with the default model filled in
    provider: str  # the provider id: "anthropic", "openrouter", "custom-<id>"…
    pricing: Pricing | None


# Where langchain-anthropic reports a prompt-cache write: in `cache_creation`, or (when Anthropic
# breaks it down by lifetime) under the lifetime's key with `cache_creation` at 0.
_CACHE_WRITE_KEYS = ("cache_creation", "ephemeral_5m_input_tokens", "ephemeral_1h_input_tokens")


def cache_tokens(usage: Any) -> tuple[int, int]:
    """(read, written): the prompt tokens a provider read from its prompt cache and wrote to it, from
    LangChain's `usage_metadata` (both are part of its `input_tokens`). (0, 0) when it says nothing."""
    details = (usage or {}).get("input_token_details") or {}
    read = int(details.get("cache_read") or 0)
    written = sum(int(details.get(key) or 0) for key in _CACHE_WRITE_KEYS)
    return read, written


# Output caps from the budget (see `output_cap`): never fewer tokens than this, and no cap at all
# when the budget leaves room for more (the model's own limit applies then).
MIN_OUTPUT_CAP = 256
MAX_OUTPUT_CAP = 16_000


def output_cap(remaining_usd: float | None, price: Pricing | None, prompt_chars: int) -> int | None:
    """How many output tokens the budget left over pays for, after this call's prompt: what one
    call may add on top of the budget. None when there's no budget, no price, or plenty left."""
    if remaining_usd is None or price is None or price.output_per_mtok <= 0:
        return None
    prompt_usd = pricing.cost_usd(price, prompt_chars // pricing.CHARS_PER_TOKEN, 0) or 0.0
    tokens = int(round(max(remaining_usd - prompt_usd, 0.0) * 1_000_000 / price.output_per_mtok, 6))
    if tokens >= MAX_OUTPUT_CAP:
        return None
    return max(tokens, MIN_OUTPUT_CAP)


def cap_output(model: Runnable[Any, Any], chat_model: BaseChatModel, cap: int | None) -> Runnable[Any, Any]:
    """`model` (the chat model, maybe with tools bound) limited to `cap` output tokens. Both
    LangChain classes we use take `max_tokens`: ChatAnthropic sends it as is, and ChatOpenAI sends
    it as `max_completion_tokens` (the newer name). A model already limited to fewer is left alone."""
    if cap is None:
        return model
    own = getattr(chat_model, "max_tokens", None)
    if isinstance(own, int) and own <= cap:
        return model
    return model.bind(max_tokens=cap)


# After OpenRouter's model list can't be fetched, prices for that organization stay unknown this
# long before trying again, so runs don't each wait for a list that isn't coming.
PRICE_RETRY_SECONDS = 60.0


class ModelResolver:
    """The chat model for one run: org key > environment key > stand-in."""

    def __init__(
        self,
        settings: Settings,
        sessionmaker: async_sessionmaker[AsyncSession],
        secrets: SecretBox,
        catalog: ModelCatalog | None = None,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = utcnow,
    ) -> None:
        self.settings = settings
        self.sessionmaker = sessionmaker
        self.secrets = secrets
        self.catalog = catalog
        self.clock = clock
        self.now = now  # the moment a price is asked for: table prices are effective-dated
        # (org id, member id) → when its list last failed, and one fetch per key at a time. The
        # member is None for the organization's (or the server's) key, the one prices come from.
        self._price_failed_at: dict[tuple[uuid.UUID, uuid.UUID | None], float] = {}
        self._price_locks: dict[tuple[uuid.UUID, uuid.UUID | None], asyncio.Lock] = {}

    async def price(self, org_id: uuid.UUID, model_id: str, requester_id: uuid.UUID | None = None) -> ModelPrice:
        """The model's price: OpenRouter's from its model list, the built-in providers' from
        `pricing.PRICE_TABLE` as it stands now (the run asks right before each model call, so a
        dated change applies from the first call after it), and none for custom servers. Never
        fails: an unknown price is None. Prices are the same for every key, so OpenRouter's list
        comes from the organization's key (or the server's); only when neither exists does the
        requester's own key fetch it."""
        full_id = model_id or self.settings.default_model_id
        provider_id, _, model = full_id.partition(":")
        spec = BUILT_IN.get(provider_id)
        if spec is None:  # a custom server
            return ModelPrice(full_id, provider_id, None)
        if spec.kind != "openrouter":
            return ModelPrice(full_id, provider_id, pricing.table_price(spec.kind, model, at=self.now()))
        return ModelPrice(full_id, provider_id, await self._openrouter_price(org_id, model, requester_id))

    async def _openrouter_price(self, org_id: uuid.UUID, model: str, requester_id: uuid.UUID | None) -> Pricing | None:
        if self.catalog is None:
            return None
        models = self.catalog.cached(org_id, "openrouter")
        if models is None:  # not listed since the API started: fetch the list once (it's cached)
            models, has_key = await self._fetch_openrouter_prices(org_id, self.catalog, None)
            if not has_key and requester_id is not None:
                models, _ = await self._fetch_openrouter_prices(org_id, self.catalog, requester_id)
        if models is None:
            return None
        return next((info.pricing for info in models if info.model == model), None)

    async def _fetch_openrouter_prices(
        self, org_id: uuid.UUID, catalog: ModelCatalog, member_id: uuid.UUID | None
    ) -> tuple[list[ModelInfo] | None, bool]:
        """OpenRouter's model list, and whether there was a key to ask with: the organization's (or
        the server's) when `member_id` is None, else that member's own key only. One caller per key
        at a time: the others wait and read the cache. After a failure, None for
        `PRICE_RETRY_SECONDS` without asking again, for that key only, so one member's revoked key
        never holds up anyone else's prices."""
        slot = (org_id, member_id)
        lock = self._price_locks.setdefault(slot, asyncio.Lock())
        async with lock:
            if member_id is None and (models := catalog.cached(org_id, "openrouter")) is not None:
                return models, True  # fetched while this call waited
            failed_at = self._price_failed_at.get(slot)
            if failed_at is not None and self.clock() - failed_at < PRICE_RETRY_SECONDS:
                return None, True
            try:
                async with self.sessionmaker() as db:
                    connection = await provider_service.connection_for(
                        db, org_id, "openrouter", self.settings, self.secrets, requester_id=member_id
                    )
                if connection is None or (member_id is not None and connection.source != "member"):
                    return None, False
                models = await catalog.models(org_id, connection)
            except Exception as error:  # a price is never worth failing a run for
                logger.warning("OpenRouter prices unavailable for org %s: %s", org_id, type(error).__name__)
                self._price_failed_at[slot] = self.clock()
                return None, True
            self._price_failed_at.pop(slot, None)
            return models, True

    async def __call__(self, org_id: uuid.UUID, model_id: str, requester_id: uuid.UUID | None = None) -> BaseChatModel:
        """`model_id` is "provider:model" (e.g. "groq:llama-3.3-70b-versatile"). Empty = DEFAULT_MODEL_ID.
        The key: `requester_id`'s own (whoever the run works for), else the org's, else the server's."""
        provider_id, _, model = (model_id or self.settings.default_model_id).partition(":")
        try:
            async with self.sessionmaker() as db:
                connection = await provider_service.connection_for(
                    db, org_id, provider_id, self.settings, self.secrets, requester_id=requester_id
                )
            if connection is None:
                delay = 0.0 if self.settings.environment == "test" else STAND_IN_WORD_SECONDS
                return stand_in_model(provider_id, word_delay=delay)
            base_url = connection.base_url
            transport = None
            if connection.kind == "custom" and base_url:
                allow_private = self.settings.allow_private_model_urls
                base_url = await check_base_url(base_url, allow_private=allow_private)
                # The check above gives a clear error before the run starts; the transport
                # checks again on every connection and connects to the checked address.
                transport = GuardedTransport(allow_private=allow_private)
        except ProviderError as error:
            raise ModelUnavailable(f"{provider_id}: {error}") from error
        except AppError as error:
            raise ModelUnavailable(error.message) from error
        return adapter_for(connection.kind).chat_model(model, connection.api_key, base_url, transport=transport)


# Request headers that carry a provider key: OpenAI-style bearer tokens, Anthropic, Azure-style.
_KEY_HEADERS = ("authorization", "x-api-key", "api-key")


def keys_in(error: BaseException) -> list[str]:
    """The keys the failed request sent, read from the error itself.

    The provider SDKs attach the request to their errors, and the request carries the key in a
    header. Scrubbing by pattern alone misses keys of a format we don't know (a custom server's
    key can be anything), so the exact key is taken out too. Follows `__cause__`/`__context__`,
    since LangChain re-raises SDK errors as its own."""
    found: list[str] = []
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        headers = getattr(getattr(current, "request", None), "headers", None)
        if headers is not None:
            for name in _KEY_HEADERS:
                value = str(headers.get(name) or "")
                value = value.removeprefix("Bearer ").removeprefix("bearer ").strip()
                if value:
                    found.append(value)
        current = current.__cause__ or current.__context__
    return found


# Statuses that say the provider or the model can't serve us now, whatever we send: the key refused
# (401, 403), the model gone (404), a timeout (408), over a rate limit or quota (429), its own trouble
# (500 to 504, Anthropic's 529 "overloaded"). A 400 or 413 is about the request: another model would
# most likely refuse it too.
_UNAVAILABLE_STATUSES = frozenset({401, 403, 404, 408, 429, 500, 502, 503, 504, 529})
# The same, said by an exception's type: SDKs name connection trouble and timeouts this way.
_UNAVAILABLE_NAMES = (
    "ConnectError",
    "ConnectTimeout",
    "ReadTimeout",
    "Timeout",
    "APIConnectionError",
    "RemoteProtocolError",
    "ServiceUnavailable",
    "ResourceExhausted",
    "Overloaded",
)


def provider_unavailable(error: BaseException) -> bool:
    """Whether a model call failed because its provider or model can't serve us now (down, busy, over
    a limit, the key refused, the model gone), not because of what was asked: the cases where a
    backup model from elsewhere can answer instead. Follows `__cause__`/`__context__`."""
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, ModelUnavailable):
            return True
        status = getattr(current, "status_code", None) or getattr(
            getattr(current, "response", None), "status_code", None
        )
        if status in _UNAVAILABLE_STATUSES:
            return True
        if any(name in type(current).__name__ for name in _UNAVAILABLE_NAMES):
            return True
        current = current.__cause__ or current.__context__
    return False


# How a provider says it refused a tool call the model made (its name or arguments didn't fit the
# tool): Groq checks every call against the tool's schema and answers with code "tool_use_failed".
_REFUSED_TOOL_CALL_CODES = frozenset({"tool_use_failed"})
_REFUSED_TOOL_CALL = ("tool call validation failed", "failed to call a function")
# The provider's own words are enough for the model to fix its call; a long one is cut here.
REFUSAL_REASON_CHARS = 1_000


def refused_tool_call(error: BaseException) -> str | None:
    """The provider's reason when it refused a tool call the model made, else None. The model can
    fix such a call and try again, unlike other bad requests. Follows `__cause__`/`__context__`."""
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        body = getattr(current, "body", None)
        said = body.get("message") if isinstance(body, dict) else None
        reason = said if isinstance(said, str) and said else str(current)
        if getattr(current, "code", None) in _REFUSED_TOOL_CALL_CODES or any(
            phrase in reason.lower() for phrase in _REFUSED_TOOL_CALL
        ):
            return reason[:REFUSAL_REASON_CHARS]
        current = current.__cause__ or current.__context__
    return None


# How providers say that a request's picture is what they won't take ("No endpoints found that support
# image input", "unknown variant `image_url`", "At most 0 image(s) may be provided").
_ABOUT_PICTURES = re.compile(r"\bimages?\b|image_url|\bvision\b|multimodal", re.IGNORECASE)


def refused_pictures(error: BaseException) -> bool:
    """Whether the provider refused the request (400, 404, 415, 422; 500 from Ollama) for a picture in it:
    its model reads only text, or can't read this one. Follows `__cause__`/`__context__`."""
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if getattr(current, "status_code", None) in (400, 404, 415, 422, 500) and _ABOUT_PICTURES.search(str(current)):
            return True
        current = current.__cause__ or current.__context__
    return False


def request_too_big(error: BaseException) -> bool:
    """Whether the provider refused the request for its size: longer than the model reads (LangChain's
    adapters raise `ContextOverflowError`; other providers say so in words) or bigger than it takes at
    once (413, like Groq's "Request too large" past its per-minute token limit). Sending less may work;
    waiting won't. Follows `__cause__`/`__context__`."""
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, ContextOverflowError):
            return True
        status = getattr(current, "status_code", None) or getattr(
            getattr(current, "response", None), "status_code", None
        )
        lowered = str(current).lower()
        if status == 413 or "request too large" in lowered:
            return True
        if any(phrase in lowered for phrase in _TOO_LONG) or _GEMINI_TOO_LONG.search(lowered):
            return True
        current = current.__cause__ or current.__context__
    return False


# How providers say how long to wait in words: Groq and OpenAI "Please try again in 1m12.5s" (a Go
# duration), Gemini "Please retry in 25.4s".
_WAIT_SAID = re.compile(r"(?:try again|retry) in ((?:\d+(?:\.\d+)?(?:ms|h|m|s))+)", re.IGNORECASE)
_WAIT_PART = re.compile(r"(\d+(?:\.\d+)?)(ms|h|m|s)", re.IGNORECASE)
_SECONDS_PER = {"ms": 0.001, "s": 1, "m": 60, "h": 3600}


def _wait_asked(error: BaseException) -> float | None:
    """How many seconds the provider asked us to wait before trying again, when it said: its
    `retry-after-ms` or `retry-after` header (in seconds), else its own words. The provider SDKs
    already wait out a short one before giving up. Follows `__cause__`/`__context__`."""
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        headers = getattr(getattr(current, "response", None), "headers", None)
        if headers is not None:
            for header, per_second in (("retry-after-ms", 1000), ("retry-after", 1)):
                try:
                    seconds = float(headers.get(header) or "") / per_second
                except ValueError:
                    continue  # absent, or a date (no provider BotDesk talks to sends one)
                if math.isfinite(seconds) and seconds >= 0:
                    return seconds
        if said := _WAIT_SAID.search(str(current)):
            return sum(float(amount) * _SECONDS_PER[unit.lower()] for amount, unit in _WAIT_PART.findall(said.group(1)))
        current = current.__cause__ or current.__context__
    return None


def _plural(count: int, unit: str) -> str:
    return f"{count} {unit}" + ("" if count == 1 else "s")


def _wait_in_words(seconds: float) -> str:
    """A wait as people read it, rounded up: "8 seconds", "15 minutes", "2 hours 4 minutes"."""
    whole = max(1, math.ceil(seconds))
    if whole < 90:
        return _plural(whole, "second")
    minutes = math.ceil(whole / 60)
    if minutes < 90:
        return _plural(minutes, "minute")
    hours, minutes = divmod(minutes, 60)
    return _plural(hours, "hour") + (f" {_plural(minutes, 'minute')}" if minutes else "")


def describe_model_error(error: Exception, *secrets: str) -> str:
    """A model call failed mid-run: say why in words people can act on. Never includes a key:
    the key the request carried (and any in `secrets`) is removed exactly, whatever its format,
    and anything else that looks like a key is removed by pattern."""
    status = getattr(error, "status_code", None)
    lowered = str(error).lower()
    if status in (401, 403) or "invalid api key" in lowered or "incorrect api key" in lowered:
        return "The model provider refused the API key. An owner or admin can replace it in Settings → Models & keys."
    # Before rate limits: Groq's "too large" names its per-minute token limit.
    if status == 413 or "request too large" in lowered:
        return (
            "This request is too big for the model: the bot's tools and the chat add up to more than the "
            "provider takes at once. Switch off tools this bot doesn't need in its Tools tab, or pick a model "
            "with a higher limit."
        )
    if "maximum number of items is 128" in lowered or "too many tools" in lowered:
        return "This bot has more tools than the model accepts (128 at most). Switch some off in its Tools tab."
    if any(phrase in lowered for phrase in _TOO_LONG) or _GEMINI_TOO_LONG.search(lowered):
        return (
            "The chat and the bot's tools are longer than this model can read. Switch off tools this bot doesn't need "
            "in its Tools tab, or pick a model that reads more."
        )
    if any(phrase in lowered for phrase in _NO_TOOLS):
        return "This model can't use tools. Pick another model in the bot's settings."
    if reason := refused_tool_call(error):
        return (
            "The model called a tool the wrong way, so its provider refused the call: "
            f"{scrub(reason, *secrets, *keys_in(error))}. Try again, or pick another model in the bot's settings."
        )
    if status == 404 or "model_not_found" in lowered or "does not exist" in lowered:
        return "The provider doesn't offer this model any more. Pick another one in the bot's settings."
    if status == 429:
        if "insufficient_quota" in lowered:  # out of credit: waiting won't help, whatever the provider says
            return (
                "The model provider says this API key is out of credit or over its plan's quota. Add credit with the "
                "provider, or use another key in Settings → Models & keys."
            )
        if (wait := _wait_asked(error)) is not None:
            return (
                f"The model provider says we're over its rate limit. Try again in {_wait_in_words(wait)}, "
                "or pick another model in the bot's settings."
            )
        return "The model provider says we're over its rate limit or quota. Try again in a little while."
    if isinstance(status, int) and status >= 500:  # 500 to 504, and Anthropic's 529 "overloaded"
        return "The model provider had a problem on its side. Try again in a moment."
    return f"The model couldn't reply: {scrub(str(error), *secrets, *keys_in(error))}"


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
