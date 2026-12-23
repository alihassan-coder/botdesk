"""Pick the chat model for a bot: `ModelResolver` turns a bot's "provider:model" into a LangChain
chat model with the requester's own key for that provider, else the organization's, else the one the
server lends. Keys are decrypted only here, right before the run uses them. A bot without a model of
its own gets the default model (`services/default_model.py`).

With no key for the provider, the run fails and says so; with STAND_IN_MODEL=true (the tests, or
trying BotDesk offline) the bot gets the stand-in model, so the whole flow (runs, streaming, tools,
approvals) works without one. The stand-in is deterministic:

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

import httpx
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
from src.model_providers.preferred import PREFERRED
from src.model_providers.problems import (
    ProblemCode,
    cant_use_tools,
    causes,
    not_on_the_free_tier,
    problem_code,
    status_of,
    takes_no_more_at_once,
    too_long,
    too_many_tools,
)
from src.runtime.prompt import from_another_bot, tells_the_time
from src.services import default_model, pricing, provider_service
from src.services.default_model import LocalAgents
from src.services.desktop_service import BotInChat
from src.services.model_catalog import ModelCatalog

logger = logging.getLogger(__name__)

NO_MODEL = (
    "This bot has no AI model to use yet. Add an API key in Settings → Models & keys, or use a plan you already "
    "have, like Claude Code or Codex, with the BotDesk desktop app."
)
PLAN_NOT_STARTED = (
    "This bot has no model of its own, and BotDesk starts your AI plan by itself only for a message you write, in "
    "a chat that hasn't read anything from outside. To use your plan here too, choose it as the bot's model or as "
    "the default in Settings → Models & keys."
)
NO_KEY_FOR_ITS_MODEL = (
    "This bot's model needs a key for {provider}, and there's none for you to use. Add one in Settings → "
    "Models & keys, or pick another model for the bot."
)
# What a run without any key says it uses when STAND_IN_MODEL is on.
STAND_IN_MODEL_ID = f"anthropic:{PREFERRED['anthropic'][0]}"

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
        last = next((message for message in reversed(messages) if not tells_the_time(message)), None)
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


def provider_name(provider_id: str, otherwise: str = "The model provider") -> str:
    """A provider as people know it ("OpenAI"), or `otherwise` for a custom server."""
    spec = BUILT_IN.get(provider_id)
    return spec.name if spec else otherwise


class ModelUnavailable(Exception):
    """The bot's model can't be used (its key can't be read, or its server's address isn't allowed).
    The message is safe to show as the run's error; `code` is the run's error code."""

    def __init__(self, message: str, code: ProblemCode | None = None) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class ModelPrice:
    """Which model a call uses, as recorded in usage, its price and how much it reads (None = unknown)."""

    model_id: str  # "provider:model", with the default model filled in
    provider: str  # the provider id: "anthropic", "openrouter", "custom-<id>"…
    pricing: Pricing | None
    context_window: int | None = None  # tokens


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


# Output caps from the budget (see `output_cap`): never fewer tokens than this. A model that doesn't say how much
# it writes isn't told more than MAX_OUTPUT_CAP, which could be more than it takes: then its own limit applies.
MIN_OUTPUT_CAP = 256
MAX_OUTPUT_CAP = 16_000


def output_cap(remaining_usd: float | None, price: Pricing | None, prompt_chars: int) -> int | None:
    """How many output tokens the budget left over pays for, after this call's prompt: what one
    call may add on top of the budget. None when there's no budget or no price."""
    if remaining_usd is None or price is None or price.output_per_mtok <= 0:
        return None
    prompt_usd = pricing.cost_usd(price, prompt_chars // pricing.CHARS_PER_TOKEN, 0) or 0.0
    tokens = int(round(max(remaining_usd - prompt_usd, 0.0) * 1_000_000 / price.output_per_mtok, 6))
    return max(tokens, MIN_OUTPUT_CAP)


def cap_output(model: Runnable[Any, Any], chat_model: BaseChatModel, cap: int | None) -> Runnable[Any, Any]:
    """`model` (the chat model, maybe with tools bound) limited to `cap` output tokens. Both
    LangChain classes we use take `max_tokens`: ChatAnthropic sends it as is, and ChatOpenAI sends
    it as `max_completion_tokens` (the newer name). A model already limited to fewer is left alone."""
    if cap is None:
        return model
    own = getattr(chat_model, "max_tokens", None)
    if cap >= (own if isinstance(own, int) else MAX_OUTPUT_CAP):
        return model
    return model.bind(max_tokens=cap)


# After a provider's model list can't be fetched, prices for that organization stay unknown this
# long before trying again, so runs don't each wait for a list that isn't coming.
PRICE_RETRY_SECONDS = 60.0
LIST_SECONDS = 10.0  # a run waits no longer for a list


class ModelResolver:
    """The chat model for one run: the requester's key > the organization's > the server's, if it lends it."""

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
        # (org id, provider id, member id) → when its list last failed, and one fetch per key at a time. The
        # member is None for the organization's (or the server's) key, the one prices come from.
        self._price_failed_at: dict[tuple[uuid.UUID, str, uuid.UUID | None], float] = {}
        self._price_locks: dict[tuple[uuid.UUID, str, uuid.UUID | None], asyncio.Lock] = {}

    async def price(self, org_id: uuid.UUID, model_id: str, requester_id: uuid.UUID | None = None) -> ModelPrice:
        """The model's price: OpenRouter's from its model list, the built-in providers' from
        `pricing.PRICE_TABLE` as it stands now (the run asks right before each model call, so a
        dated change applies from the first call after it), and none for custom servers. Never
        fails: an unknown price is None. Prices are the same for every key, so OpenRouter's list
        comes from the organization's key (or the server's); only when neither exists does the
        requester's own key fetch it. How much the model reads comes from the same lists: fetched for
        a custom server too (a small model is most often there), else only if it's listed already."""
        full_id = model_id or await self._default_for_price(org_id, requester_id)
        provider_id, _, model = full_id.partition(":")
        spec = BUILT_IN.get(provider_id)
        ask = provider_id.startswith("custom-") or (spec is not None and spec.kind == "openrouter")
        info = await self._listed(org_id, provider_id, model, requester_id, ask=ask)
        reads = info.context_window if info else None
        if spec is None:  # a custom server
            return ModelPrice(full_id, provider_id, None, reads)
        if spec.kind != "openrouter":
            return ModelPrice(full_id, provider_id, pricing.table_price(spec.kind, model, at=self.now()), reads)
        return ModelPrice(full_id, provider_id, info.pricing if info else None, reads)

    async def _default_for_price(self, org_id: uuid.UUID, requester_id: uuid.UUID | None) -> str:
        try:
            return await self.default(org_id, requester_id, local_agents="none") or ""
        except ModelUnavailable:
            return ""

    async def _listed(
        self, org_id: uuid.UUID, provider_id: str, model: str, requester_id: uuid.UUID | None, *, ask: bool
    ) -> ModelInfo | None:
        """The model as its provider lists it. `ask`: fetch the list when nobody has since the API started
        (then it's cached)."""
        if self.catalog is None:
            return None
        models = self.catalog.cached(org_id, provider_id)
        if models is None and ask:
            models, has_key = await self._fetch_list(org_id, self.catalog, provider_id, None)
            if not has_key and requester_id is not None:
                models, _ = await self._fetch_list(org_id, self.catalog, provider_id, requester_id)
        return next((info for info in models or [] if info.model == model), None)

    async def _fetch_list(
        self, org_id: uuid.UUID, catalog: ModelCatalog, provider_id: str, member_id: uuid.UUID | None
    ) -> tuple[list[ModelInfo] | None, bool]:
        """The provider's model list, and whether there was a key to ask with: the organization's (or
        the server's) when `member_id` is None, else that member's own key only. One caller per key
        at a time: the others wait and read the cache. After a failure, None for
        `PRICE_RETRY_SECONDS` without asking again, for that key only, so one member's revoked key
        never holds up anyone else's prices."""
        slot = (org_id, provider_id, member_id)
        lock = self._price_locks.setdefault(slot, asyncio.Lock())
        async with lock:
            if member_id is None and (models := catalog.cached(org_id, provider_id)) is not None:
                return models, True  # fetched while this call waited
            failed_at = self._price_failed_at.get(slot)
            if failed_at is not None and self.clock() - failed_at < PRICE_RETRY_SECONDS:
                return None, True
            try:
                async with self.sessionmaker() as db:
                    connection = await provider_service.connection_for(
                        db, org_id, provider_id, self.settings, self.secrets, requester_id=member_id
                    )
                if connection is None or (member_id is not None and connection.source != "member"):
                    return None, False
                async with asyncio.timeout(LIST_SECONDS):
                    models = await catalog.models(org_id, connection)
            except Exception as error:  # a price is never worth failing a run for
                logger.warning("%s's models unavailable for org %s: %s", provider_id, org_id, type(error).__name__)
                self._price_failed_at[slot] = self.clock()
                return None, True
            self._price_failed_at.pop(slot, None)
            return models, True

    async def default(
        self,
        org_id: uuid.UUID,
        requester_id: uuid.UUID | None = None,
        *,
        local_agents: LocalAgents = "any",
        chat: BotInChat | None = None,
    ) -> str | None:
        """The id of the model a bot without one uses for this requester, or None when there's nothing.
        `local_agents`: which of their own may be it. Raises `ModelUnavailable` when all there is is a
        saved key that can't be read: whoever added it must hear that, not "there's no key"."""
        async with self.sessionmaker() as db:
            choices = await default_model.choices_for(
                db, self.settings, self.secrets, org_id, requester_id, local_agents=local_agents, chat=chat
            )
        if found := await default_model.pick(org_id, choices, self.catalog):
            return found.id
        if choices.unreadable:
            raise ModelUnavailable(choices.unreadable, "provider_key_invalid")
        return STAND_IN_MODEL_ID if self.settings.stand_in_model else None

    async def __call__(self, org_id: uuid.UUID, model_id: str, requester_id: uuid.UUID | None = None) -> BaseChatModel:
        """`model_id` is "provider:model" (e.g. "groq:llama-3.3-70b-versatile"). Empty = the default model.
        The key: `requester_id`'s own (whoever the run works for), else the org's, else the server's."""
        model_id = model_id or await self.default(org_id, requester_id, local_agents="none") or ""
        if not model_id:
            raise ModelUnavailable(NO_MODEL, "no_model")
        provider_id, _, model = model_id.partition(":")
        try:
            async with self.sessionmaker() as db:
                connection = await provider_service.connection_for(
                    db, org_id, provider_id, self.settings, self.secrets, requester_id=requester_id
                )
            if connection is None:
                if not self.settings.stand_in_model:
                    raise ModelUnavailable(
                        NO_KEY_FOR_ITS_MODEL.format(provider=provider_name(provider_id, "its provider")), "no_model"
                    )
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
            raise ModelUnavailable(f"{provider_name(provider_id)}: {error}", "provider_key_invalid") from error
        except AppError as error:
            raise ModelUnavailable(error.message) from error
        listed = await self._listed(org_id, provider_id, model, requester_id, ask=False)
        return adapter_for(connection.kind).chat_model(
            model,
            connection.api_key,
            base_url,
            transport=transport,
            max_output=listed.max_output if listed else None,
        )


# Request headers that carry a provider key: OpenAI-style bearer tokens, Anthropic, Azure-style.
_KEY_HEADERS = ("authorization", "x-api-key", "api-key")


def keys_in(error: BaseException) -> list[str]:
    """The keys the failed request sent, read from the error itself.

    The provider SDKs attach the request to their errors, and the request carries the key in a
    header. Scrubbing by pattern alone misses keys of a format we don't know (a custom server's
    key can be anything), so the exact key is taken out too. Follows `__cause__`/`__context__`,
    since LangChain re-raises SDK errors as its own."""
    found: list[str] = []
    for cause in causes(error):
        headers = getattr(getattr(cause, "request", None), "headers", None)
        if headers is None:
            continue
        for name in _KEY_HEADERS:
            value = str(headers.get(name) or "")
            value = value.removeprefix("Bearer ").removeprefix("bearer ").strip()
            if value:
                found.append(value)
    return found


# Its own trouble (500 to 504, Anthropic's 529 "overloaded"), a timeout (408) or a door it keeps shut for
# this account (403: a country, an API that's switched off), whatever we send.
_PASSING_STATUSES = frozenset({408, 500, 502, 503, 504, 529})
_TROUBLE_STATUSES = _PASSING_STATUSES | {403}
# The same, said by an exception's type: SDKs name connection trouble and timeouts this way.
_UNREACHABLE_NAMES = (
    "ConnectError",
    "ConnectTimeout",
    "ReadTimeout",
    "Timeout",
    "APIConnectionError",
    "RemoteProtocolError",
)
_UNAVAILABLE_NAMES = (*_UNREACHABLE_NAMES, "ServiceUnavailable", "ResourceExhausted", "Overloaded")
# Refusals another provider's model wouldn't make: the key, the account, the limit or the model itself.
_UNAVAILABLE_CODES = frozenset(
    {"provider_key_invalid", "provider_no_credit", "provider_rate_limited", "model_unavailable"}
)


def _said(error: BaseException) -> str:
    """Everything the provider said: SDK errors keep part of it only in their `body`."""
    return f"{error} {getattr(error, 'body', None) or ''}"


def _unreachable(error: BaseException) -> bool:
    return any(name in type(cause).__name__ for cause in causes(error) for name in _UNREACHABLE_NAMES)


def model_error_code(error: BaseException) -> ProblemCode | None:
    """The run's `error_code` for a failed model call, or None when it's nothing a button can fix."""
    if refused_tool_call(error):
        return None
    if any(isinstance(cause, ContextOverflowError) for cause in causes(error)):
        return "context_too_long"
    return next((code for cause in causes(error) if (code := problem_code(status_of(cause), _said(cause)))), None)


def provider_unavailable(error: BaseException) -> bool:
    """Whether a model call failed because its provider or model can't serve us now (down, busy, over
    a limit, out of credit, the key refused, the model gone or without tools), not because of what was
    asked: the cases where a backup model from elsewhere can answer instead."""
    for cause in causes(error):
        if isinstance(cause, ModelUnavailable) or status_of(cause) in _TROUBLE_STATUSES:
            return True
        if any(name in type(cause).__name__ for name in _UNAVAILABLE_NAMES):
            return True
    return model_error_code(error) in _UNAVAILABLE_CODES


def passes_by_itself(error: BaseException) -> bool:
    """Whether the same model may well answer in a moment: too much at once, the provider's own trouble, or a
    connection that dropped. Not a key, a model or a request it refuses. Follows `__cause__`/`__context__`."""
    if (code := model_error_code(error)) is not None:
        return code == "provider_rate_limited"
    return any(
        status_of(cause) in _PASSING_STATUSES
        or isinstance(cause, httpx.TransportError)
        or any(name in type(cause).__name__ for name in _UNAVAILABLE_NAMES)
        for cause in causes(error)
    )


# How a provider says it refused a tool call the model made (its name or arguments didn't fit the
# tool): Groq checks every call against the tool's schema and answers with code "tool_use_failed".
_REFUSED_TOOL_CALL_CODES = frozenset({"tool_use_failed"})
_REFUSED_TOOL_CALL = ("tool call validation failed", "failed to call a function")
# The provider's own words are enough for the model to fix its call; a long one is cut here.
REFUSAL_REASON_CHARS = 1_000


def refused_tool_call(error: BaseException) -> str | None:
    """The provider's reason when it refused a tool call the model made, else None. The model can
    fix such a call and try again, unlike other bad requests. Follows `__cause__`/`__context__`."""
    for cause in causes(error):
        body = getattr(cause, "body", None)
        said = body.get("message") if isinstance(body, dict) else None
        reason = said if isinstance(said, str) and said else str(cause)
        if getattr(cause, "code", None) in _REFUSED_TOOL_CALL_CODES or any(
            phrase in reason.lower() for phrase in _REFUSED_TOOL_CALL
        ):
            return reason[:REFUSAL_REASON_CHARS]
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
    return any(
        isinstance(cause, ContextOverflowError)
        or takes_no_more_at_once(status_of(cause), str(cause))
        or too_long(str(cause))
        for cause in causes(error)
    )


# How providers say how long to wait in words: Groq and OpenAI "Please try again in 1m12.5s" (a Go
# duration), Gemini "Please retry in 25.4s".
_WAIT_SAID = re.compile(r"(?:try again|retry) in ((?:\d+(?:\.\d+)?(?:ms|h|m|s))+)", re.IGNORECASE)
_WAIT_PART = re.compile(r"(\d+(?:\.\d+)?)(ms|h|m|s)", re.IGNORECASE)
_SECONDS_PER = {"ms": 0.001, "s": 1, "m": 60, "h": 3600}


def _wait_asked(error: BaseException) -> float | None:
    """How many seconds the provider asked us to wait before trying again, when it said: its
    `retry-after-ms` or `retry-after` header (in seconds), else its own words. The provider SDKs
    already wait out a short one before giving up. Follows `__cause__`/`__context__`."""
    for cause in causes(error):
        headers = getattr(getattr(cause, "response", None), "headers", None)
        if headers is not None:
            for header, per_second in (("retry-after-ms", 1000), ("retry-after", 1)):
                try:
                    seconds = float(headers.get(header) or "") / per_second
                except ValueError:
                    continue  # absent, or a date (no provider BotDesk talks to sends one)
                if math.isfinite(seconds) and seconds >= 0:
                    return seconds
        if said := _WAIT_SAID.search(str(cause)):
            return sum(float(amount) * _SECONDS_PER[unit.lower()] for amount, unit in _WAIT_PART.findall(said.group(1)))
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


def describe_model_error(error: Exception, *secrets: str, who: str = "The model provider") -> str:
    """A model call failed mid-run: say why in words people can act on. `who` names the provider.
    Never includes a key: the key the request carried (and any in `secrets`) is removed exactly,
    whatever its format, and anything else that looks like a key is removed by pattern."""
    if reason := refused_tool_call(error):
        return (
            "The model called a tool the wrong way, so its provider refused the call: "
            f"{scrub(reason, *secrets, *keys_in(error))}. Try again, or pick another model in the bot's settings."
        )
    code = model_error_code(error)
    if code == "provider_key_invalid":
        return f"{who} refused the API key. An owner or admin can replace it in Settings → Models & keys."
    if code == "provider_no_credit":  # waiting won't help, whatever the provider says
        return (
            f"{who} says this API key is out of credit or over its plan's quota. Add credit with the "
            "provider, or use another key in Settings → Models & keys."
        )
    if code == "context_too_long":
        return _too_long_sentence(error)
    if code == "model_unavailable":
        return _model_unavailable_sentence(error)
    if code == "provider_rate_limited":
        if (wait := _wait_asked(error)) is not None:
            return (
                f"{who} says we're over its rate limit. Try again in {_wait_in_words(wait)}, "
                "or pick another model in the bot's settings."
            )
        return f"{who} says we're over its rate limit or quota. Try again in a little while."
    status = next((found for cause in causes(error) if (found := status_of(cause))), None)
    if status is not None and status >= 500:  # 500 to 504, and Anthropic's 529 "overloaded"
        return f"{who} had a problem on its side. Try again in a moment."
    if _unreachable(error):
        return f"{who} didn't answer. Try again in a moment."
    return f"The model couldn't reply: {scrub(_words_of(error), *secrets, *keys_in(error))}"


def _too_long_sentence(error: BaseException) -> str:
    if any(takes_no_more_at_once(status_of(cause), str(cause)) for cause in causes(error)):
        return (
            "This request is too big for the model: the bot's tools and the chat add up to more than the "
            "provider takes at once. Switch off tools this bot doesn't need in its Tools tab, or pick a model "
            "with a higher limit."
        )
    return (
        "The chat and the bot's tools are longer than this model can read. Switch off tools this bot doesn't need "
        "in its Tools tab, or pick a model that reads more."
    )


def _model_unavailable_sentence(error: BaseException) -> str:
    said = " ".join(_said(cause) for cause in causes(error))
    if too_many_tools(said):
        return "This bot has more tools than the model accepts (128 at most). Switch some off in its Tools tab."
    if cant_use_tools(said):
        return "This model can't use tools. Pick another model in the bot's settings."
    if not_on_the_free_tier(said):
        return (
            "This model isn't part of the provider's free plan. Pick another model in the bot's settings, "
            "or turn on billing with the provider."
        )
    return (
        "The provider doesn't offer this model any more. Pick another one in the bot's settings or, if it uses the "
        "default model, in Settings → Models & keys."
    )


def _words_of(error: Exception) -> str:
    """The provider's own sentence, without the JSON the SDKs wrap it in."""
    body = getattr(error, "body", None)
    inner = body.get("error", body) if isinstance(body, dict) else None
    message = inner.get("message") if isinstance(inner, dict) else None
    return message if isinstance(message, str) and message else str(error)
