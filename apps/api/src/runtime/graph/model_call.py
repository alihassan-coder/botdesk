"""Talking to the model: one call, streamed into the chat, its usage recorded and checked against
the budget, with the backup model when the provider can't answer."""

import logging
import math
import time
from dataclasses import dataclass, replace
from typing import Any, cast

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    BaseMessage,
    HumanMessage,
    message_chunk_to_message,
)
from langchain_core.runnables import Runnable

from src.core.database import utcnow
from src.model_providers.prompt_cache import without_cache_points
from src.plugins.registry import RegisteredTool
from src.runtime import tool_search
from src.runtime.chat_model import (
    ModelPrice,
    ModelUnavailable,
    StandInModel,
    cache_tokens,
    cap_output,
    describe_model_error,
    model_error_code,
    output_cap,
    provider_name,
    provider_unavailable,
    refused_pictures,
    refused_tool_call,
    request_too_big,
)
from src.runtime.compaction import compact
from src.runtime.graph.correcting import as_words
from src.runtime.graph.deps import RunDeps
from src.runtime.graph.errors import BudgetReached, ModelCallFailed
from src.runtime.graph.pictures import PICTURE_CHARS, Picture, can_see, shown_to, with_pictures
from src.runtime.lesson_tool import TELL_LESSON_SPEC
from src.runtime.plans import UPDATE_PLAN_SPEC
from src.runtime.read_result import READ_RESULT_SPEC
from src.runtime.skills import READ_SKILL_SPEC
from src.runtime.token_batcher import BackgroundSender, TokenBatcher
from src.services import (
    pricing,
    usage_service,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ModelCall:
    """One model call of a step, whichever model makes it."""

    messages: list[BaseMessage]
    tools: list[RegisteredTool]
    with_find_tools: bool
    with_read_skill: bool
    message_id: str | None  # the reply its words stream into; None: nobody watches (a helper, ADR 0047)
    separator: str  # before the reply's first piece: this step's text follows an earlier step's
    remaining_usd: float | None
    prompt_chars: int
    pictures: tuple[Picture, ...] = ()  # shown next to the messages they belong to (`pictures.py`)
    pictures_refused: bool = False  # the model wouldn't take them: it's told so instead
    with_plan: bool = True  # with tools, it may also show its plan in the chat (`update_plan`)
    with_read_result: bool = False  # with tools, it can read the rest of a long result (`read_result`)
    with_lesson: bool = False  # with tools, it passes on how a person wants it done from now on (`suggest_lesson`)
    # No tool at all, and what its tools answered as text: the bot corrects its answer (`correcting.py`).
    only_words: bool = False


# A tool call its provider refused (its name or arguments didn't fit the tool): the model is told why
# and asked again, at most this many times per model call.
REFUSED_TOOL_CALL_RETRIES = 2

REFUSED_TOOL_CALL_NOTE = (
    "[BotDesk] The model provider refused your last tool call: {reason}\n"
    "Call the tool again with a name and arguments that fit its schema, or answer without it."
)


async def ask_model(deps: RunDeps, call: ModelCall, model_id: str, price: ModelPrice) -> AIMessage:
    """One model's answer (see `_ask_model`), with three ways to get past a refusal before any of the
    reply reached the chat; whatever they change goes with this call only, never into the chat or
    the run's turns. Raises `ModelCallFailed`.

    - Pictures it doesn't take (only some models say so before): asked again with a line in their place.
    - Too big (longer than the model reads, or than a free tier takes at once): sent once more with
      what the run read cut short (`compact(tight=True)`).
    - A tool call the provider refused (Groq checks every call against the tool's schema): the model
      is told why and asked again, at most REFUSED_TOOL_CALL_RETRIES times."""
    asked, retries, shrunk = call, 0, False
    while True:
        try:
            return await _ask_model(deps, asked, model_id, price)
        except ModelCallFailed as failed:
            if failed.no_pictures:
                logger.info("Run %s: %s doesn't take pictures; asking again without", deps.run_id, model_id)
                if deps.pictures is not None:  # one known to see refused these: only for this run
                    whose = deps.org_id if can_see(model_id) is None else deps.run_id
                    deps.pictures.refused_by.add((whose, model_id))
                call, asked = replace(call, pictures_refused=True), replace(asked, pictures_refused=True)
            elif failed.too_big and not shrunk:
                shrunk = True
                logger.info("Run %s: too big for %s; sending what it read cut short", deps.run_id, model_id)
                call, asked = _shrunk(call), _shrunk(asked)
            elif failed.refusal is not None and retries < REFUSED_TOOL_CALL_RETRIES and not call.only_words:
                retries += 1
                logger.info(
                    "Run %s: %s's tool call was refused (%s); asking again", deps.run_id, model_id, failed.refusal
                )
                note = HumanMessage(content=REFUSED_TOOL_CALL_NOTE.format(reason=failed.refusal))
                asked = replace(call, messages=[*call.messages, note])
            else:
                raise
            # The refused call may have cost something: the budget is checked again before each retry.
            asked = replace(asked, remaining_usd=await _check_budget(deps, price, asked.prompt_chars))


def _shrunk(call: ModelCall) -> ModelCall:
    messages = compact(call.messages, tight=True, reads_again=call.with_read_result)
    pictures = call.pictures[-1:]  # the newest
    chars = sum(len(str(message.content)) for message in messages) + PICTURE_CHARS * len(pictures)
    return replace(call, messages=messages, pictures=pictures, prompt_chars=chars)


async def _ask_model(deps: RunDeps, call: ModelCall, model_id: str, price: ModelPrice) -> AIMessage:
    """Stream one model's answer to the chat. Its usage is recorded however the call ends (tokens a
    failed or stopped call used are billed too). Raises `ModelCallFailed`."""
    try:
        chat_model = await deps.model_for(model_id)
    except ModelUnavailable as error:
        raise ModelCallFailed(str(error), backup_may_answer=True, code=error.code) from error
    # Each call may pass the budget by at most this many output tokens (budgets are soft, §4.2).
    cap = output_cap(call.remaining_usd, price.pricing, call.prompt_chars)
    offered: Runnable[Any, Any] = chat_model
    if not call.only_words:
        offered = _with_tools(
            chat_model,
            call.tools,
            with_find_tools=call.with_find_tools,
            with_read_skill=call.with_read_skill,
            with_plan=call.with_plan,
            with_read_result=call.with_read_result,
            with_lesson=call.with_lesson,
        )
    model = cap_output(offered, chat_model, cap)
    messages, seen = call.messages, False
    if call.pictures and not isinstance(chat_model, StandInModel):
        seen = shown_to(deps, model_id) and not call.pictures_refused
        messages = await with_pictures(deps, messages, call.pictures, seen=seen)
    if call.only_words:
        messages = without_cache_points(as_words(messages))
    streamed = Streamed()
    try:
        return await _stream_reply(
            deps,
            model,
            messages,
            call.message_id,
            streamed,
            separator=call.separator,
            who=provider_name(price.provider),
        )
    except ModelCallFailed as failed:
        failed.no_pictures = seen and streamed.output_chars == 0 and refused_pictures(failed)
        raise
    finally:
        tokens = usage_of(streamed, call.prompt_chars)
        if tokens and not isinstance(chat_model, StandInModel):  # the stand-in costs nothing
            await deps.unstoppable(_record_usage(deps, price, tokens))


async def _check_budget(deps: RunDeps, price: ModelPrice, prompt_chars: int) -> float | None:
    """Before each model call (§4.2): stop if this month's spend plus a small estimate of this call
    would pass the bot's or the organization's budget. Returns what's left (None = no limit)."""
    estimate = pricing.estimate_usd(price.pricing, prompt_chars)
    async with deps.sessionmaker() as db:
        check = await usage_service.check_budget(
            db, org_id=deps.org_id, bot_id=deps.bot_id, estimate_usd=estimate, now=utcnow()
        )
    if check.stop:
        raise BudgetReached(check.stop)
    return check.remaining_usd


@dataclass
class Streamed:
    """What one model call has sent back so far. The caller holds it, so a call that fails or is
    stopped partway still shows what it used."""

    answer: AIMessageChunk | None = None
    output_chars: int = 0  # reply text and tool call arguments streamed so far
    complete: bool = False  # the stream ended normally

    # (input, output) tokens: the largest count any chunk reported, None if none did. Not their sum:
    # some providers (Gemini) repeat their running totals on every chunk, others send input first
    # and output last; the largest is right for both.
    reported: tuple[int, int] | None = None
    # (read, written): the input tokens read from the provider's prompt cache and written to it,
    # the largest any chunk reported (part of the input above).
    cached: tuple[int, int] = (0, 0)

    def add(self, chunk: AIMessageChunk) -> None:
        self.answer = chunk if self.answer is None else self.answer + chunk
        args = sum(len(call.get("args") or "") for call in chunk.tool_call_chunks)
        self.output_chars += len(chunk.text) + args
        if usage := chunk.usage_metadata:
            seen = self.reported or (0, 0)
            self.reported = (
                max(seen[0], int(usage.get("input_tokens", 0))),
                max(seen[1], int(usage.get("output_tokens", 0))),
            )
            read, written = cache_tokens(usage)
            self.cached = (max(self.cached[0], read), max(self.cached[1], written))


@dataclass(frozen=True)
class TokensUsed:
    input_tokens: int  # the whole prompt, cached tokens included
    output_tokens: int
    estimated: bool = False  # guessed from characters, not reported by the provider
    cache_read_tokens: int = 0  # of the input: read from the provider's prompt cache
    cache_write_tokens: int = 0  # of the input: written to it


def usage_of(streamed: Streamed, prompt_chars: int) -> TokensUsed | None:
    """The tokens to record for one call, or None to record nothing.

    - A finished call records what the provider reported (a model that reports nothing records nothing).
    - A call that failed or was stopped records what was reported so far. Providers often report
      output tokens only at the end, so its output counts at least the streamed characters / 4.
    - With nothing reported, a call that streamed something records an estimate: the prompt's
      characters / 4 in, the streamed characters / 4 out. One that streamed nothing records nothing.
    """
    reported = streamed.reported
    read, written = streamed.cached
    if streamed.complete:
        return TokensUsed(*reported, cache_read_tokens=read, cache_write_tokens=written) if reported else None
    guessed_output = math.ceil(streamed.output_chars / pricing.CHARS_PER_TOKEN)
    if reported:
        input_tokens, output_tokens = reported
        estimated = guessed_output > output_tokens
        return TokensUsed(
            input_tokens,
            max(output_tokens, guessed_output),
            estimated=estimated,
            cache_read_tokens=read,
            cache_write_tokens=written,
        )
    if not streamed.output_chars:
        return None
    return TokensUsed(prompt_chars // pricing.CHARS_PER_TOKEN, guessed_output, estimated=True)


async def _record_usage(deps: RunDeps, price: ModelPrice, tokens: TokensUsed) -> None:
    """After each model call: one short insert with its tokens and cost."""
    try:
        async with deps.sessionmaker() as db:
            usage_service.record(
                db,
                org_id=deps.org_id,
                bot_id=deps.bot_id,
                run_id=deps.run_id,
                provider=price.provider,
                model_id=price.model_id,
                input_tokens=tokens.input_tokens,
                output_tokens=tokens.output_tokens,
                cache_read_tokens=tokens.cache_read_tokens,
                cache_write_tokens=tokens.cache_write_tokens,
                cost_usd=pricing.cost_usd(
                    price.pricing,
                    tokens.input_tokens,
                    tokens.output_tokens,
                    cache_read_tokens=tokens.cache_read_tokens,
                    cache_write_tokens=tokens.cache_write_tokens,
                ),
                estimated=tokens.estimated,
            )
            await db.commit()
    except Exception:  # the reply matters more than its bookkeeping
        logger.exception("Couldn't record usage for run %s", deps.run_id)


def _with_tools(
    model: BaseChatModel,
    offered: list[RegisteredTool],
    *,
    with_find_tools: bool,
    with_read_skill: bool,
    with_plan: bool,
    with_read_result: bool,
    with_lesson: bool,
) -> Runnable[Any, Any]:
    """The model, told about the tools it may call: `read_skill` (skills) and `find_tools` (on-demand
    tools) first, so the start of the list stays the same as found tools join at its end (providers
    cache it). Models that can't call tools answer without them."""
    read = [READ_SKILL_SPEC] if with_read_skill else []
    find = [tool_search.FIND_TOOLS_SPEC] if with_find_tools else []
    # Its plan, for a bot that works with tools (a model that can't use tools still answers without any).
    plan = [UPDATE_PLAN_SPEC] if with_plan and (offered or read or find) else []
    rest = [READ_RESULT_SPEC] if with_read_result and (offered or find) else []
    lesson = [TELL_LESSON_SPEC] if with_lesson and (offered or read or find) else []
    tools = [*read, *find, *plan, *rest, *lesson, *(tool.for_model() for tool in offered)]
    if not tools:
        return model
    try:
        return model.bind_tools(tools)
    except NotImplementedError:
        return model


async def _stream_reply(
    deps: RunDeps,
    model: Runnable[Any, Any],
    prompt: list[BaseMessage],
    message_id: str | None,
    streamed: Streamed,
    *,
    separator: str,
    who: str,
) -> AIMessage:
    """Send the reply's text to the chat in small batches as it arrives (nothing, without a `message_id`),
    and return the whole answer (text and tool calls). `separator` goes before the first piece, when there
    is one. `who`: the provider, named in the error when it can't answer.
    The answer builds up in `streamed`, which the caller reads even when this fails."""

    async def save_delta(text: str) -> None:
        await deps.reporter.send("message_delta", {"messageId": message_id, "botId": str(deps.bot_id), "text": text})

    batcher = TokenBatcher()
    async with BackgroundSender(save_delta) as sender:
        try:
            async for chunk in model.astream(prompt):
                streamed.add(chunk)
                if message_id is not None and (token := str(chunk.text)):
                    if separator:
                        token, separator = separator + token, ""
                    if batch := batcher.add(token, now=time.monotonic()):
                        sender.send(batch)
        except Exception as error:
            # Another model may answer, or this one again, only if nothing reached the chat yet: never a
            # reply written twice.
            unavailable = provider_unavailable(error) and streamed.output_chars == 0
            nothing_said = streamed.answer is None or not streamed.answer.text
            raise ModelCallFailed(
                describe_model_error(error, who=who),
                backup_may_answer=unavailable,
                refusal=refused_tool_call(error) if nothing_said else None,
                too_big=nothing_said and request_too_big(error),
                code=model_error_code(error),
            ) from error
        streamed.complete = True
        if rest := batcher.flush():
            sender.send(rest)
    if streamed.answer is None:
        return AIMessage(content="")
    return cast(AIMessage, message_chunk_to_message(streamed.answer))
