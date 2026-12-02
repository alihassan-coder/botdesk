"""A run as a LangGraph graph (agents-and-plugins.md §4, handoffs ADR 0014):

    load_context → recall → call_model ─┬─ no tool calls ─→ save_reply → remember
                                        └─ tool calls ─→ prepare_call ─┬─ team.handoff ─→ hand_off ─┐
                                                                       ├─ auto ──→ execute_tool ────┤
                                                                       ├─ ask ───→ approval_gate ───┤
                                                                       └─ deny ─────────────────────┤
                                                      finish_call ←─────────────────────────────────┘
                     (calls left) → prepare_call
                     (none left, tasks handed off) → save_progress → wait_for_tasks → call_model
                     (none left) → call_model

Tool calls are handled one at a time (ADR 0004 §7). A step that handed off tasks ends with the
run paused in `wait_for_tasks` (an `interrupt`, like `approval_gate`) until every task has ended;
then the model reads their results and goes on, writing a new message. The checkpointer saves the state after
every node, keyed by the run id. Each node is safe to run twice (§4.1): when a paused run
resumes, `approval_gate` starts again from its first line, which is why it does nothing but
pause. Side effects happen only in `execute_tool`, after the decision is saved.
"""

import asyncio
import json
import logging
import math
import time
import uuid
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import Any, Literal, TypedDict, cast

from botdesk_plugin_sdk import RiskClass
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
from langchain_core.runnables import Runnable
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from langgraph.types import interrupt
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.config import Settings
from src.core.database import utcnow
from src.models.bot import Bot, SecurityLevel
from src.models.run import Run
from src.models.task import Task
from src.plugins.core import CORE_PLUGIN_IDS
from src.plugins.registry import RegisteredTool, ToolRegistry
from src.plugins.team import HANDOFF_TOOL, HandoffArgs, is_team_tool
from src.runtime import loop_guard, tool_pipeline, tool_search, toolset
from src.runtime.chat_model import (
    ModelPrice,
    ModelUnavailable,
    StandInModel,
    cap_output,
    describe_model_error,
    output_cap,
    provider_unavailable,
)
from src.runtime.compaction import compact
from src.runtime.limits import RunLimits, limit_reached
from src.runtime.memory import MemoryScope, MemoryService
from src.runtime.plans import UPDATE_PLAN, UPDATE_PLAN_SPEC, plan_part, plan_steps, updated_text
from src.runtime.policy import LEVELS, looser_than
from src.runtime.prompt import (
    COMPUTER_RUN_TOOL,
    HistoryLine,
    PluginTools,
    TaskBrief,
    Teammate,
    build_prompt,
    new_message_text,
    results_text,
)
from src.runtime.reporter import RunReporter
from src.runtime.skills import READ_SKILL, READ_SKILL_SPEC, SkillCard, not_found_text, read_text
from src.runtime.token_batcher import BackgroundSender, TokenBatcher
from src.runtime.tool_access import ToolAccessProvider
from src.runtime.tool_pipeline import ToolCallRequest, finished_event
from src.services import (
    pricing,
    run_event_service,
    run_service,
    skill_service,
    task_service,
    tool_execution_service,
    usage_service,
)
from src.services.mcp_server_service import McpRuntime, is_mcp_plugin
from src.services.task_service import Refused
from src.services.tool_execution_service import RunRef

logger = logging.getLogger(__name__)

STEP_SEPARATOR = "\n\n"  # between the text of two model steps in one reply
# Steps that only plan or look something up (their calls are all among these) don't use the run's step
# limit, up to FREE_STEPS of them per run: a bot that keeps its plan up to date gets as many working
# steps as one that doesn't, and one that only plans still stops. `steps_used` still counts every step.
FREE_TOOLS = frozenset({UPDATE_PLAN, tool_search.FIND_TOOLS, READ_SKILL})
FREE_STEPS = 10
ANSWER_REMINDER = (
    "[BotDesk] You haven't written an answer yet. Write it now for the people in this chat, from what "
    "you've found so far."
)


class RunError(Exception):
    """A run can't go on. The message is shown to people as the run's error."""


class ModelCallFailed(RunError):
    """A model call failed. `backup_may_answer`: its provider or model can't serve us now (down, busy,
    over a limit, the key refused) and nothing reached the chat, so the bot's backup model may answer."""

    def __init__(self, message: str, *, backup_may_answer: bool) -> None:
        super().__init__(message)
        self.backup_may_answer = backup_may_answer


class LimitReached(RunError):
    """The run used its steps or its time. It fails with `code` "limit", so the web can offer to
    carry on with a fresh run (Continue)."""

    code = "limit"


class BudgetReached(RunError):
    """The bot or its organization is out of budget this month. The run fails with `code` "budget",
    so the web can show the message with a way to raise the budget."""

    code = "budget"


class RunStopped(Exception):
    """Someone pressed Stop."""


class CallState(TypedDict, total=False):
    """The tool call going through the pipeline now."""

    toolCallId: str
    tool: str
    executionId: str
    decision: str  # auto | ask | deny | invalid, then approved | denied after the gate
    approvalId: str | None
    refusal: str | None  # what the model is told when the call doesn't run
    result: str | None  # what the model is told when it ran
    failed: bool  # it ran and failed (the loop guard counts these)


class RunState(TypedDict, total=False):
    bot_name: str
    instructions: str
    model_id: str
    security_level: str
    # The bot's and the run's own level without the ceiling (missing in old checkpoints: the same
    # as `security_level`), so a refusal can say the organization's ceiling caused it.
    own_security_level: str
    tainted: bool
    member_id: str | None
    group: bool  # a group chat: messages are labelled with who wrote them (missing in old checkpoints: a DM)
    guest: bool  # pulled into someone's DM by an @mention (ADR 0009; missing in old checkpoints: no)
    hop: int  # 0 when a person's message started the run (missing in old checkpoints: 0)
    memory_on: bool  # the bot's memory switch when the run started (missing in old checkpoints)
    # Oldest first, ending with the trigger: {"fromThisBot", "text", "authorType", "author"}
    # (checkpoints saved before speaker labels have only the first two).
    history: list[dict[str, Any]]
    # The chat's summary of messages older than `history` (ADR 0019; missing in old checkpoints: none).
    summary: str | None
    memories: list[str]
    reply_message_id: str
    reply: str  # the text of every model step so far, joined
    turns: list[dict[str, Any]]  # this run's tool round trips, as LangChain message dicts
    pending_calls: list[dict[str, Any]]  # tool calls not handled yet: {"id", "name", "args"}
    call: CallState
    # Approvals asked for in this run. Kept for checkpoints already saved; the reply's cards
    # now come from the tool calls recorded in the database (`reply_cards`).
    approval_ids: list[str]
    # Handoffs (ADR 0014); all missing in older checkpoints.
    handoff_task_ids: list[str]  # tasks handed off in this stretch, not waited for yet
    shown_execution_ids: list[str]  # tool calls whose cards are in an earlier message of this run
    # A child run's task: {"taskId", "fromBotName", "fromBotHandle", "requesterName"}.
    task: dict[str, Any] | None
    teammates: list[dict[str, Any]]  # {"name", "handle", "role"}: the org's other bots, by name
    more_teammates: int  # how many more bots the organization has than `teammates` lists
    # Messages sent with "send now" that this run has taken into `turns` (ADR 0022; missing in older
    # checkpoints: none), so one taken just before a restart is read again, never twice.
    taken_message_ids: list[str]
    # On-demand tools (ADR 0024; missing in older checkpoints: none): the bot's most used tools when
    # the run started, and the tools found for this run (matching its message, then `find_tools`), in order.
    most_used_tools: list[str]
    found_tools: list[str]
    # Skills (ADR 0025; missing in older checkpoints: none): the bot's skills when the run started,
    # {"name", "description"}, as its system prompt lists them. `read_skill` reads them fresh.
    skills: list[dict[str, str]]
    # The backup model (missing in older checkpoints: none): answers when `model_id`'s provider can't
    # serve us, then becomes `model_id` for the rest of the run, and this is emptied.
    backup_model_id: str
    # Its plan as last shown (`update_plan`): [{"step", "status"}] (missing in older checkpoints: none).
    plan: list[dict[str, str]]
    # Steps not counted against the step limit (FREE_STEPS; missing in older checkpoints: none).
    free_steps: int
    # The model answered with nothing and was reminded to answer (`ANSWER_REMINDER`, once per run):
    # `answer_again` for the step that reminded it, `reminded` from then on (missing in older checkpoints: no).
    answer_again: bool
    reminded: bool
    # Tool calls in a row that failed or were refused, for the loop guard (missing in older checkpoints: 0).
    failures_in_a_row: int
    # The bot's [model, backup] as last read (missing in older checkpoints): when they change mid-run,
    # the next step takes them; while they don't, a backup that took over keeps the run.
    configured_models: list[str]
    # Whether `run_reads` ran the step's next calls together (else they go one at a time). Transient.
    read_together: bool


@dataclass(frozen=True)
class RunDeps:
    """Everything the nodes use that isn't state. Passed in per run, never saved in checkpoints."""

    run_id: uuid.UUID
    org_id: uuid.UUID
    bot_id: uuid.UUID
    thread_id: uuid.UUID
    limits: RunLimits
    started_at: float  # time.monotonic() when this stretch of the run started
    sessionmaker: async_sessionmaker[AsyncSession]
    reporter: RunReporter
    memory: MemoryService
    model_for: Callable[[str], Awaitable[BaseChatModel]]  # model id → chat model (requester's key, else org's)
    price_for: Callable[[str], Awaitable[ModelPrice]]  # model id → its price, for budgets and usage
    in_background: Callable[[Coroutine[Any, Any, None]], None]
    # Work that must finish even if the run is stopped or the API shuts down (usage records):
    # it runs as its own tracked task, and the run waits for it without being able to cancel it.
    unstoppable: Callable[[Coroutine[Any, Any, None]], Awaitable[None]]
    registry: ToolRegistry  # every loaded tool; a run gets only its toolset's (`_toolset`)
    tool_timeout_seconds: float
    approval_expiry: timedelta
    settings: Settings  # the hop limit and run limits for runs a reply's @mentions start
    # Defers the runs' jobs in the given transaction (`RunManager.start`), before it commits.
    start_runs: Callable[[AsyncSession, list[Run]], Awaitable[None]]
    # Tools' `ctx.http` and `ctx.connection` (ADR 0010). None: tools get no web access.
    tool_access: ToolAccessProvider | None = None
    # Talking to the organization's MCP servers (ADR 0012). None: MCP tools aren't offered.
    mcp: McpRuntime | None = None

    @property
    def run_ref(self) -> RunRef:
        return RunRef(run_id=self.run_id, org_id=self.org_id, thread_id=self.thread_id, bot_id=self.bot_id)


async def _toolset(deps: RunDeps) -> toolset.Toolset:
    """The tools this run may use now, from the bot's bindings. Read fresh in every node that
    uses tools, so a tool unbound (or an account disconnected) mid-run is refused on resume."""
    async with deps.sessionmaker() as db:
        return await toolset.load(db, deps.registry, deps.run_id, deps.mcp)


def _memory_scope(state: RunState, deps: RunDeps) -> MemoryScope:
    member = state.get("member_id")
    return MemoryScope(org_id=deps.org_id, bot_id=deps.bot_id, member_id=uuid.UUID(member) if member else None)


async def _bot_memory_on(deps: RunDeps) -> bool:
    """The bot's own memory switch (Edit bot). Read fresh, so turning it off applies at once."""
    async with deps.sessionmaker() as db:
        bot = await db.get(Bot, deps.bot_id)
    return bot is not None and bot.memory_enabled


def _last_human_text(state: RunState) -> str:
    """The message the bot is answering: its trigger, the newest message from a person in its
    history (which ends at the trigger). Another bot's message is never the question."""
    return next(
        (
            line["text"]
            for line in reversed(state["history"])
            if not line["fromThisBot"] and line.get("authorType", "user") != "bot"
        ),
        "",
    )


def _history_lines(state: RunState) -> list[HistoryLine]:
    return [
        HistoryLine(
            from_this_bot=line["fromThisBot"],
            text=line["text"],
            author_type=line.get("authorType", "user"),
            author=line.get("author", ""),
        )
        for line in state["history"]
    ]


async def _level_now(state: RunState, deps: RunDeps, db: AsyncSession) -> tuple[SecurityLevel, bool]:
    """The run's level for a tool decision now, read again before every call: the bot's level, the
    run's own and the organization's ceiling as they are now, so making the bot (or the organization)
    stricter reaches a run already going at its next call. Also whether the ceiling, not the bot's or
    the run's own level, is what sets it. A bot that's gone gets the strictest level: fail closed."""
    now = await run_service.bot_now(db, deps.run_id)
    if now is None:
        return "read-only", False
    return now.security_level, looser_than(now.own_security_level, now.security_level)


def _models_now(state: RunState, now: run_service.BotNow) -> tuple[str, str]:
    """The step's model and backup. The bot's own, as they are now; but a run whose backup took over
    (`backup_model_id` emptied) keeps it, unless someone has since changed the bot's models."""
    configured = [now.model_id, now.backup_model_id]
    loaded = state.get("configured_models") or [state["model_id"], state.get("backup_model_id") or ""]
    if configured != loaded:
        return now.model_id, now.backup_model_id
    return state["model_id"], state.get("backup_model_id") or ""


def _security_level(state: RunState) -> SecurityLevel:
    """The run's effective level when it loaded its context (the organization's ceiling, the bot's
    level, the run's own). Anything unexpected falls back to the strictest one (fail closed)."""
    level = state.get("security_level", "")
    return level if level in LEVELS else "read-only"


async def load_context(state: RunState, runtime: Runtime[RunDeps]) -> RunState:
    async with runtime.context.sessionmaker() as db:
        context = await run_service.run_context(db, runtime.context.run_id)
        await db.commit()  # taint carried over from the history is saved on the run
        # Core tools are always offered anyway: they don't take the most-used places.
        most_used = await tool_execution_service.most_used(
            db,
            runtime.context.bot_id,
            since=utcnow() - tool_search.MOST_USED_WINDOW,
            limit=tool_search.MOST_USED,
            exclude_plugins=CORE_PLUGIN_IDS,
        )
        skills = await skill_service.cards_of_bot(db, runtime.context.bot_id)
    return {
        "bot_name": context.bot_name,
        "instructions": context.instructions,
        "model_id": context.model_id,
        "backup_model_id": context.backup_model_id,
        "configured_models": [context.model_id, context.backup_model_id or ""],
        "security_level": context.security_level,
        "own_security_level": context.own_security_level,
        "tainted": context.tainted,
        "member_id": str(context.member_id) if context.member_id else None,
        "group": context.group,
        "guest": context.guest,
        "hop": context.hop,
        "memory_on": context.memory_enabled,
        "task": _task_state(context.task) if context.task else None,
        "teammates": [{"name": m.name, "handle": m.handle, "role": m.role} for m in context.teammates],
        "more_teammates": context.more_teammates,
        "summary": context.summary,
        "history": [
            {
                "fromThisBot": line.from_this_bot,
                "text": line.text,
                "authorType": line.author_type,
                "author": line.author,
            }
            for line in context.history
        ],
        "turns": [],
        "pending_calls": [],
        "approval_ids": [],
        "most_used_tools": most_used,
        "skills": [{"name": skill.name, "description": skill.description} for skill in skills],
    }


def _task_state(task: TaskBrief) -> dict[str, Any]:
    return {
        "taskId": task.task_id,
        "fromBotName": task.from_bot_name,
        "fromBotHandle": task.from_bot_handle,
        "requesterName": task.requester_name,
    }


def _task_brief(state: RunState) -> TaskBrief | None:
    task = state.get("task")
    if not task:
        return None
    return TaskBrief(
        task_id=str(task.get("taskId", "")),
        task="",
        context=None,
        from_bot_name=str(task.get("fromBotName", "")),
        from_bot_handle=str(task.get("fromBotHandle", "")),
        requester_name=task.get("requesterName"),
    )


def _teammates(state: RunState) -> list[Teammate]:
    return [
        Teammate(name=str(m.get("name", "")), handle=str(m.get("handle", "")), role=str(m.get("role") or ""))
        for m in state.get("teammates", [])
    ]


async def recall(state: RunState, runtime: Runtime[RunDeps]) -> RunState:
    """The top memories for the message being answered. A memory failure never fails a run."""
    deps = runtime.context
    if not state.get("memory_on", True):  # read with the run's context, a moment ago
        return {"memories": []}
    try:
        memories = await deps.memory.recall(_memory_scope(state, deps), _last_human_text(state))
    except Exception:
        logger.exception("Memory recall failed for run %s", deps.run_id)
        memories = []
    return {"memories": memories}


async def call_model(state: RunState, runtime: Runtime[RunDeps]) -> RunState:
    deps = runtime.context
    async with deps.sessionmaker() as db:
        step = await run_service.start_step(db, deps.run_id)
    if step.stop_requested:
        raise RunStopped
    elapsed = time.monotonic() - deps.started_at
    # The row's limit has grown by the free steps given since this stretch of the run started; the
    # message still names the limit it started with.
    given = step.max_steps - deps.limits.max_steps
    if reason := limit_reached(deps.limits, steps_used=step.steps_used - given, elapsed_seconds=elapsed):
        raise LimitReached(reason)

    # The bot as it is now: an edit made while it works (name, instructions, models) applies from this step.
    async with deps.sessionmaker() as db:
        now = await run_service.bot_now(db, deps.run_id)
    if now is None:
        raise RunError("This bot was removed while it worked.")
    tools_of_run = await _toolset(deps)
    found = state.get("found_tools")
    if found is None:  # the run's first call: the tools that match the message that started it
        first_offer = _offered(state, tools_of_run, [])
        found = _matching_names(first_offer, tools_of_run, _trigger_text(state), limit=tool_search.PRESELECTED)
    offered = _offered(state, tools_of_run, found)
    prompt = build_prompt(
        bot_name=now.name,
        instructions=now.instructions,
        memories=state.get("memories", []),
        history=_history_lines(state),
        group=state.get("group", False),
        guest=state.get("guest", False),
        asked_by_bot=state.get("hop", 0) > 0,
        can_hand_off=tools_of_run.get(HANDOFF_TOOL) is not None,
        has_computer=tools_of_run.get(COMPUTER_RUN_TOOL) is not None,
        teammates=_teammates(state),
        more_teammates=state.get("more_teammates", 0),
        task=_task_brief(state),
        summary=state.get("summary"),
        more_tools=_more_tools(tools_of_run) if offered.on_demand else None,
        skills=_skill_cards(state),
    )
    turns = state.get("turns", [])
    prompt_chars = sum(len(str(message.content)) for message in [*prompt, *messages_from_dict(turns)])
    model_id, backup = _models_now(state, now)
    price = await deps.price_for(model_id)
    remaining_usd = await _check_budget(deps, price, prompt_chars)
    # The reply's id is chosen at the first step, so every streamed piece and the saved message share it.
    message_id = state.get("reply_message_id") or str(uuid.uuid4())
    earlier = state.get("reply", "")
    # Messages sent with "send now" join only now, after the checks that could end the run.
    taken_before = state.get("taken_message_ids", [])
    news = await _take_new_messages(deps, already=taken_before)
    turns = [*turns, *(message_to_dict(HumanMessage(content=text)) for text in news.values())]
    # Older tool results are cut short once a run has read a lot (compaction): the state keeps them whole.
    messages = compact([*prompt, *messages_from_dict(turns)])
    call = ModelCall(
        messages=messages,
        tools=offered.tools,
        with_find_tools=offered.on_demand,
        with_read_skill=bool(state.get("skills")),
        message_id=message_id,
        separator=STEP_SEPARATOR if earlier else "",
        remaining_usd=remaining_usd,
        prompt_chars=sum(len(str(message.content)) for message in messages),
    )
    try:
        try:
            answer = await _ask_model(deps, call, model_id, price)
        except ModelCallFailed as failed:
            if not (failed.backup_may_answer and backup and backup != model_id):
                raise
            # Its provider can't serve us now and nothing reached the chat: the backup answers, and
            # serves the rest of the run (each step would otherwise wait out the provider's retries).
            logger.warning("Run %s: %s failed (%s); the backup model %s answers", deps.run_id, model_id, failed, backup)
            model_id, backup = backup, ""
            price = await deps.price_for(model_id)
            # Its own budget check: the backup may cost more. BudgetReached gives the messages back below.
            call = replace(call, remaining_usd=await _check_budget(deps, price, call.prompt_chars))
            answer = await _ask_model(deps, call, model_id, price)
    except Exception:
        # The model never read them: their own runs answer them (not on Stop, which cancels instead).
        await _give_back(deps, list(news))
        raise
    text = answer.text
    calls = [{"id": call["id"], "name": call["name"], "args": call["args"]} for call in answer.tool_calls]
    free_steps = state.get("free_steps", 0)
    only_planning = bool(calls) and free_steps < FREE_STEPS and all(call["name"] in FREE_TOOLS for call in calls)
    # Some models stop without a word (often right after a tool's answer): remind them once, in the
    # run's turns only (never saved to the chat), rather than post an empty reply. The empty answer
    # itself isn't kept: some providers refuse an empty assistant message.
    answer_again = not calls and not text.strip() and not state.get("reminded", False)
    if answer_again:
        turns = [*turns, message_to_dict(HumanMessage(content=ANSWER_REMINDER))]
    if only_planning or answer_again:  # the quiet step is free too, so a bot quiet on its last step still answers
        free_steps += 1
        async with deps.sessionmaker() as db:
            await run_service.give_free_step(db, deps.run_id)
    return {
        "free_steps": free_steps,
        "answer_again": answer_again,
        "reminded": state.get("reminded", False) or answer_again,
        "reply": earlier + STEP_SEPARATOR + text if earlier and text else earlier or text,
        "reply_message_id": message_id,
        "turns": [*turns, message_to_dict(answer)] if calls else turns,
        "pending_calls": calls,
        "taken_message_ids": [*taken_before, *(str(message_id) for message_id in news)],
        "found_tools": found,
        "model_id": model_id,
        "backup_model_id": backup,
        "configured_models": [now.model_id, now.backup_model_id],
        "bot_name": now.name,
        "instructions": now.instructions,
        "security_level": now.security_level,
        "own_security_level": now.own_security_level,
    }


@dataclass(frozen=True)
class ModelCall:
    """One model call of a step, whichever model makes it."""

    messages: list[BaseMessage]
    tools: list[RegisteredTool]
    with_find_tools: bool
    with_read_skill: bool
    message_id: str
    separator: str  # before the reply's first piece: this step's text follows an earlier step's
    remaining_usd: float | None
    prompt_chars: int


async def _ask_model(deps: RunDeps, call: ModelCall, model_id: str, price: ModelPrice) -> AIMessage:
    """Stream one model's answer to the chat. Its usage is recorded however the call ends (tokens a
    failed or stopped call used are billed too). Raises `ModelCallFailed`."""
    try:
        chat_model = await deps.model_for(model_id)
    except ModelUnavailable as error:
        raise ModelCallFailed(str(error), backup_may_answer=True) from error
    # Each call may pass the budget by at most this many output tokens (budgets are soft, §4.2).
    cap = output_cap(call.remaining_usd, price.pricing, call.prompt_chars)
    with_tools = _with_tools(
        chat_model, call.tools, with_find_tools=call.with_find_tools, with_read_skill=call.with_read_skill
    )
    model = cap_output(with_tools, chat_model, cap)
    streamed = Streamed()
    try:
        return await _stream_reply(deps, model, call.messages, call.message_id, streamed, separator=call.separator)
    finally:
        tokens = usage_of(streamed, call.prompt_chars)
        if tokens and not isinstance(chat_model, StandInModel):  # the stand-in costs nothing
            await deps.unstoppable(_record_usage(deps, price, tokens))


def _offered(state: RunState, tools: toolset.Toolset, found: list[str]) -> tool_search.OfferedTools:
    """The tools a model call of this run gets (ADR 0024): all of a small set; else core, most used and found."""
    most_used = state.get("most_used_tools", [])
    return tool_search.tools_for_call(tools.tools(), core_plugins=CORE_PLUGIN_IDS, most_used=most_used, found=found)


def _matching_names(offered: tool_search.OfferedTools, tools: toolset.Toolset, query: str, *, limit: int) -> list[str]:
    """The names of the bot's tools not offered yet that best match `query` (none when it gets all of them)."""
    if not offered.on_demand:
        return []
    names = {tool.plugin_id: _plugin_name(tools, tool.plugin_id) for tool in offered.not_offered}
    return [tool.name for tool in tool_search.search(offered.not_offered, query, plugin_names=names, limit=limit)]


def _trigger_text(state: RunState) -> str:
    """The message that started the run, whoever wrote it: what its first call's tools are matched to.
    (Only for choosing among the bot's own tools; another bot's message is still never an instruction.)"""
    history = state.get("history") or []
    return str(history[-1]["text"]) if history else ""


def _plugin_name(tools: toolset.Toolset, plugin_id: str) -> str:
    plugin = tools.plugin(plugin_id)
    return plugin.name if plugin else plugin_id


def _more_tools(tools: toolset.Toolset) -> list[PluginTools]:
    """The plugins whose tools the bot looks up: every one that isn't core, with how many tools it has
    in all (the same at every step, so the system prompt doesn't change and stays cached). What it's for
    only when it's built in: an MCP server's own description came from outside, so it stays out of the
    system prompt; the name an admin gave it doesn't."""
    counts: dict[str, int] = {}
    for tool in tools.tools():
        if tool.plugin_id not in CORE_PLUGIN_IDS:
            counts[tool.plugin_id] = counts.get(tool.plugin_id, 0) + 1
    more = []
    for plugin_id, count in counts.items():
        plugin = tools.plugin(plugin_id)
        about = "" if plugin is None or is_mcp_plugin(plugin_id) else plugin.description
        more.append(PluginTools(name=_plugin_name(tools, plugin_id), tools=count, about=about))
    return more


async def _take_new_messages(deps: RunDeps, *, already: list[str]) -> dict[uuid.UUID, str]:
    """Messages sent with "send now" while this run works (ADR 0022), as {message id: the text the
    model reads}, oldest first. Ones taken just now have their own queued runs reported finished
    (the chat stops showing them as waiting) and are reported read; ones taken before a restart
    come back without new events."""
    async with deps.sessionmaker() as db:
        taken = await run_service.take_new_messages(db, deps.run_id, already=set(already))
        if not taken:
            return {}
        for new in taken:
            if not new.fresh:
                continue
            run_event_service.add_event(
                db,
                org_id=deps.org_id,
                thread_id=deps.thread_id,
                run_id=new.run_id,
                kind="run_finished",
                data={"status": "cancelled"},
            )
            deps.reporter.add(db, "message_read", {"messageId": str(new.message_id)})
        await db.commit()
    deps.reporter.announce()
    return {new.message_id: new_message_text(new.line.author, new.line.text) for new in taken}


async def _give_back(deps: RunDeps, message_ids: list[uuid.UUID]) -> None:
    """The step that took these messages failed: queue their own runs again, so each is answered.
    Saved first, then the jobs in a transaction of their own: a run that still has its old job
    waiting refuses a second one, and that refusal mustn't undo the runs being queued again (a run
    left without a job is picked up by the recovery pass anyway)."""
    if not message_ids:
        return
    async with deps.sessionmaker() as db:
        runs = await run_service.give_back(db, deps.run_id, message_ids)
        await db.commit()
    if runs:
        async with deps.sessionmaker() as db:
            await deps.start_runs(db, runs)
            await db.commit()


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


@dataclass(frozen=True)
class TokensUsed:
    input_tokens: int
    output_tokens: int
    estimated: bool = False  # guessed from characters, not reported by the provider


def usage_of(streamed: Streamed, prompt_chars: int) -> TokensUsed | None:
    """The tokens to record for one call, or None to record nothing.

    - A finished call records what the provider reported (a model that reports nothing records nothing).
    - A call that failed or was stopped records what was reported so far. Providers often report
      output tokens only at the end, so its output counts at least the streamed characters / 4.
    - With nothing reported, a call that streamed something records an estimate: the prompt's
      characters / 4 in, the streamed characters / 4 out. One that streamed nothing records nothing.
    """
    reported = streamed.reported
    if streamed.complete:
        return TokensUsed(*reported) if reported else None
    guessed_output = math.ceil(streamed.output_chars / pricing.CHARS_PER_TOKEN)
    if reported:
        input_tokens, output_tokens = reported
        if guessed_output > output_tokens:
            return TokensUsed(input_tokens, guessed_output, estimated=True)
        return TokensUsed(input_tokens, output_tokens)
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
                cost_usd=pricing.cost_usd(price.pricing, tokens.input_tokens, tokens.output_tokens),
                estimated=tokens.estimated,
            )
            await db.commit()
    except Exception:  # the reply matters more than its bookkeeping
        logger.exception("Couldn't record usage for run %s", deps.run_id)


def _with_tools(
    model: BaseChatModel, offered: list[RegisteredTool], *, with_find_tools: bool, with_read_skill: bool = False
) -> Runnable[Any, Any]:
    """The model, told about the tools it may call: `read_skill` (skills) and `find_tools` (on-demand
    tools) first, so the start of the list stays the same as found tools join at its end (providers
    cache it). Models that can't call tools answer without them."""
    read = [READ_SKILL_SPEC] if with_read_skill else []
    find = [tool_search.FIND_TOOLS_SPEC] if with_find_tools else []
    # Its plan, for a bot that works with tools (a model that can't use tools still answers without any).
    plan = [UPDATE_PLAN_SPEC] if offered or read or find else []
    tools = [*read, *find, *plan, *(tool.for_model() for tool in offered)]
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
    message_id: str,
    streamed: Streamed,
    *,
    separator: str,
) -> AIMessage:
    """Send the reply's text to the chat in small batches as it arrives, and return the whole
    answer (text and tool calls). `separator` goes before the first piece, when there is one.
    The answer builds up in `streamed`, which the caller reads even when this fails."""

    async def save_delta(text: str) -> None:
        await deps.reporter.send("message_delta", {"messageId": message_id, "botId": str(deps.bot_id), "text": text})

    batcher = TokenBatcher()
    async with BackgroundSender(save_delta) as sender:
        try:
            async for chunk in model.astream(prompt):
                streamed.add(chunk)
                if token := str(chunk.text):
                    if separator:
                        token, separator = separator + token, ""
                    if batch := batcher.add(token, now=time.monotonic()):
                        sender.send(batch)
        except Exception as error:
            # Another model may answer only if nothing reached the chat yet: never a reply written twice.
            unavailable = provider_unavailable(error) and streamed.output_chars == 0
            raise ModelCallFailed(describe_model_error(error), backup_may_answer=unavailable) from error
        streamed.complete = True
        if rest := batcher.flush():
            sender.send(rest)
    if streamed.answer is None:
        return AIMessage(content="")
    return cast(AIMessage, message_chunk_to_message(streamed.answer))


def _next_call(
    state: RunState,
) -> Literal["find_tools", "read_skill", "update_plan", "prepare_call", "run_reads"] | None:
    """Where the next pending tool call goes: `find_tools` and `read_skill` are answered by their own nodes
    (`read_skill` only for a bot with skills: for any other bot it's a tool it doesn't have). Two or more
    tool calls in a row go to `run_reads` first, which runs the reads among them at the same time."""
    pending = state.get("pending_calls")
    if not pending:
        return None
    route = _route_of(pending[0], state)
    if route == "prepare_call" and len(pending) > 1 and _route_of(pending[1], state) == "prepare_call":
        return "run_reads"
    return route


def _route_of(
    call: dict[str, Any], state: RunState
) -> Literal["find_tools", "read_skill", "update_plan", "prepare_call"]:
    name = call["name"]
    if name == tool_search.FIND_TOOLS:
        return "find_tools"
    if name == READ_SKILL and state.get("skills"):
        return "read_skill"
    if name == UPDATE_PLAN:
        return "update_plan"
    return "prepare_call"


def after_model(
    state: RunState,
) -> Literal["find_tools", "read_skill", "update_plan", "prepare_call", "run_reads", "call_model", "save_reply"]:
    return _next_call(state) or ("call_model" if state.get("answer_again") else "save_reply")


async def find_tools(state: RunState, runtime: Runtime[RunDeps]) -> RunState:
    """`find_tools` (ADR 0024): look the bot's other tools up by what it needs, and offer the matches
    from the next call on. It changes nothing in the world and only ever lists tools the bot already
    has, so no approval and no tool record; every tool it finds still meets the policy when called."""
    first, *rest = state["pending_calls"]
    query = str((first.get("args") or {}).get("query", ""))
    tools = await _toolset(runtime.context)
    found = list(state.get("found_tools") or [])
    names = _matching_names(_offered(state, tools, found), tools, query, limit=tool_search.FOUND_PER_SEARCH)
    matches = [tool for name in names if (tool := tools.get(name)) is not None]
    answer = ToolMessage(
        content=tool_search.found_text(query, matches), tool_call_id=first["id"], name=tool_search.FIND_TOOLS
    )
    return {
        "pending_calls": rest,
        "turns": [*state.get("turns", []), message_to_dict(answer)],
        # Found again after making room: moved to the end, the newest, so it's offered.
        "found_tools": [*(name for name in found if name not in names), *names],
    }


def _skill_cards(state: RunState) -> list[SkillCard]:
    return [
        SkillCard(name=str(skill.get("name", "")), description=str(skill.get("description", "")))
        for skill in state.get("skills") or []
    ]


async def read_skill(state: RunState, runtime: Runtime[RunDeps]) -> RunState:
    """`read_skill` (ADR 0025): one of the bot's skills, its instructions or a file of it. It changes
    nothing in the world and reads only the bot's own skills (read now, so one switched off mid-run
    isn't read), so no approval and no tool record. A skill is instructions an owner or admin chose,
    so its text is trusted like the bot's own; what it asks for still goes through the policy."""
    first, *rest = state["pending_calls"]
    args = first.get("args") or {}
    name = str(args.get("name", "")).strip()
    file = str(args.get("file") or "").strip() or None
    async with runtime.context.sessionmaker() as db:
        found = await skill_service.read(db, runtime.context.bot_id, name, file)
    if found is None:
        content = not_found_text(name, file, [skill.name for skill in _skill_cards(state)])
    else:
        content = read_text(name, file, found.contents, found.other_files)
    answer = ToolMessage(content=content, tool_call_id=first["id"], name=READ_SKILL)
    return {"pending_calls": rest, "turns": [*state.get("turns", []), message_to_dict(answer)]}


async def update_plan(state: RunState, runtime: Runtime[RunDeps]) -> RunState:
    """`update_plan`: the bot's plan, shown in its reply as a checklist (live, then saved with the reply).
    It changes nothing in the world and shows only the bot's own words to the chat, so no approval and no
    tool record. A plan that can't be shown is the bot's to fix (it's told why)."""
    deps = runtime.context
    first, *rest = state["pending_calls"]
    steps = plan_steps(first.get("args") or {})
    changes: RunState = {"pending_calls": rest}
    if isinstance(steps, str):
        content = steps
    else:
        content = updated_text(steps)
        changes["plan"] = steps
        await deps.reporter.send(
            "plan_updated",
            {"messageId": state.get("reply_message_id"), "botId": str(deps.bot_id), "part": plan_part(steps)},
        )
    answer = ToolMessage(content=content, tool_call_id=first["id"], name=UPDATE_PLAN)
    changes["turns"] = [*state.get("turns", []), message_to_dict(answer)]
    return changes


async def prepare_call(state: RunState, runtime: Runtime[RunDeps]) -> RunState:
    """Validate, classify, ask the policy, and save the decision. No tool runs here."""
    deps = runtime.context
    first, *rest = state["pending_calls"]
    tainted = state.get("tainted", False)
    request = ToolCallRequest(id=first["id"], name=first["name"], args=dict(first.get("args") or {}))
    tools = await _toolset(deps)
    async with deps.sessionmaker() as db:
        level, capped = await _level_now(state, deps, db)
        prepared = tool_pipeline.prepare(
            tools, request, level=level, tainted=tainted, connections=tools.connections, capped_by_ceiling=capped
        )
        recorded = await tool_pipeline.record(
            db, deps.run_ref, prepared, tainted=tainted, approval_expiry=deps.approval_expiry
        )
        execution = recorded.execution
        # Core tools (`team.handoff`) send no tool events: the handoff card is what people see.
        if recorded.created and execution.decision in ("deny", "invalid") and not is_team_tool(execution.tool_name):
            status = "denied" if execution.decision == "deny" else "failed"
            event = finished_event(execution.id, execution.tool_name, error=execution.error, status=status)
            deps.reporter.add(db, "tool_finished", event)
        await db.commit()
    deps.reporter.announce()
    call: CallState = {
        "toolCallId": request.id,
        "tool": execution.tool_name,
        "executionId": str(execution.id),
        "decision": execution.decision,
        "approvalId": str(recorded.approval.id) if recorded.approval else None,
        "refusal": execution.error,
    }
    return {"pending_calls": rest, "call": call}


async def run_reads(state: RunState, runtime: Runtime[RunDeps]) -> RunState:
    """Multitasking: the reads the model asked for together (two or more, first in the step's calls)
    run at the same time, through the same pipeline as one call (validated, decided, recorded, run at
    most once), and their answers reach the model in the order it asked. Only calls that run without
    asking and only read: anything that asks, writes or sends goes one at a time (`prepare_call`).
    Fewer than two such calls: nothing happens here (`read_together` false) and they go one at a time."""
    deps = runtime.context
    tainted = state.get("tainted", False)
    tools = await _toolset(deps)
    reads: list[tuple[dict[str, Any], tool_pipeline.PreparedCall]] = []
    async with deps.sessionmaker() as db:
        level, capped = await _level_now(state, deps, db)
        for pending in state["pending_calls"]:
            if _route_of(pending, state) != "prepare_call":
                break
            request = ToolCallRequest(id=pending["id"], name=pending["name"], args=dict(pending.get("args") or {}))
            prepared = tool_pipeline.prepare(
                tools, request, level=level, tainted=tainted, connections=tools.connections, capped_by_ceiling=capped
            )
            if prepared.decision != "auto" or prepared.risk != "read" or prepared.tool_name == HANDOFF_TOOL:
                break
            reads.append((pending, prepared))
        if len(reads) < 2:
            return {"read_together": False}
        recorded = [
            await tool_pipeline.record(
                db, deps.run_ref, prepared, tainted=tainted, approval_expiry=deps.approval_expiry
            )
            for _, prepared in reads
        ]
        await db.commit()
    run_deps = _execute_deps(deps, tools)
    outcomes = await asyncio.gather(
        *(tool_pipeline.execute(run_deps, each.execution.id) for each in recorded), return_exceptions=True
    )
    for outcome in outcomes:  # every call has finished (or stopped) before one's error ends the step
        if isinstance(outcome, BaseException):
            raise outcome
    turns = state.get("turns", [])
    failures = state.get("failures_in_a_row", 0)
    for (pending, _), each, outcome in zip(reads, recorded, outcomes, strict=True):
        assert not isinstance(outcome, BaseException)
        failures = loop_guard.failures_in_a_row(failures, failed=outcome.failed)
        text = outcome.text
        if note := loop_guard.steering_note(turns, pending["id"], failures):
            text = f"{text}\n\n{note}"
        answer = ToolMessage(content=text, tool_call_id=pending["id"], name=each.execution.tool_name)
        turns = [*turns, message_to_dict(answer)]
    return {
        "pending_calls": state["pending_calls"][len(reads) :],
        "turns": turns,
        "failures_in_a_row": failures,
        "tainted": tainted or any(not isinstance(o, BaseException) and o.tainted for o in outcomes),
        "read_together": True,
    }


def after_reads(
    state: RunState,
) -> Literal["find_tools", "read_skill", "update_plan", "prepare_call", "run_reads", "save_progress", "call_model"]:
    return after_call(state) if state.get("read_together") else "prepare_call"


def after_prepare(state: RunState) -> Literal["hand_off", "execute_tool", "approval_gate", "finish_call"]:
    decision = state["call"]["decision"]
    if decision == "auto":
        return "hand_off" if state["call"].get("tool") == HANDOFF_TOOL else "execute_tool"
    if decision == "ask":
        return "approval_gate"
    return "finish_call"


def approval_gate(state: RunState) -> RunState:
    """Pause until a person decides. RULE: nothing else happens here. On resume this node runs
    again from the top, and `interrupt` then returns the answer instead of pausing."""
    call = state["call"]
    answer = interrupt({"approvalId": call["approvalId"]})
    approved = bool(answer.get("approved"))
    return {"call": {**call, "decision": "approved" if approved else "denied", "refusal": answer.get("message")}}


def after_gate(state: RunState) -> Literal["recheck_call", "finish_call"]:
    return "recheck_call" if state["call"]["decision"] == "approved" else "finish_call"


async def recheck_call(state: RunState, runtime: Runtime[RunDeps]) -> RunState:
    """An approved call meets the policy again before it runs: the organization's ceiling may have
    dropped while it waited. Still `ask` (or `auto`): the approval stands. `deny`: the call is
    refused (`denied`, never run), its tool line and the model say why, and the approval keeps the
    person's decision. Safe to run twice: only a call still `ready` is refused."""
    deps = runtime.context
    call = state["call"]
    async with deps.sessionmaker() as db:
        row = await tool_execution_service.get(db, uuid.UUID(call["executionId"]))
        if row is None or row.status != "ready":
            return {}  # gone, or already started: the next node deals with it
        level, _ = await _level_now(state, deps, db)
        risk = cast("RiskClass", row.risk)
        policy = tool_pipeline.recheck_after_approval(level, risk, tainted=state.get("tainted", False))
        if policy is None:
            return {}
        refusal = tool_pipeline.lowered_ceiling_refusal(level, policy.risk)
        if not await tool_execution_service.refuse_approved(
            db, row.id, error=refusal, trace=f" · after approval: {policy.trace}"
        ):
            return {}
        if not is_team_tool(row.tool_name):
            event = finished_event(row.id, row.tool_name, error=refusal, status="denied")
            deps.reporter.add(db, "tool_finished", event)
        await db.commit()
    deps.reporter.announce()
    return {"call": {**call, "decision": "denied", "refusal": refusal}}


def after_recheck(state: RunState) -> Literal["hand_off", "execute_tool", "finish_call"]:
    if state["call"]["decision"] != "approved":
        return "finish_call"
    return "hand_off" if state["call"].get("tool") == HANDOFF_TOOL else "execute_tool"


async def hand_off(state: RunState, runtime: Runtime[RunDeps]) -> RunState:
    """`team.handoff`: the task, its child run and the child's job, the handoff message (or its new
    card) and the call's `succeeded` record, all in one transaction (ADR 0014 §4). A refused
    handoff marks the call `failed` and makes nothing. Safe to run twice: a call already recorded
    `succeeded` returns its result, and the task's idempotency key finds the task."""
    deps = runtime.context
    call = state["call"]
    execution_id = uuid.UUID(call["executionId"])
    async with deps.sessionmaker() as db:
        row = await tool_execution_service.get(db, execution_id)
        if row is None:
            raise RuntimeError(f"Tool execution {execution_id} is missing")
        if row.status in ("failed", "denied"):
            return {"call": {**call, "result": f"The tool failed: {row.error or 'not done.'}"}}
        if row.status == "succeeded":
            result = row.result or {}
        else:
            outcome = await task_service.hand_off(
                db,
                parent_run_id=deps.run_id,
                tool_call_id=row.tool_call_id,
                args=HandoffArgs.model_validate(row.args),
                message_id=uuid.UUID(state["reply_message_id"]),
                reply_text=state.get("reply", ""),
                exclude_execution_ids=state.get("shown_execution_ids", []),
                level=_security_level(state),
                tainted=state.get("tainted", False),
                settings=deps.settings,
            )
            if isinstance(outcome, Refused):
                await tool_execution_service.settle(db, execution_id, error=outcome.message)
                await db.commit()
                return {"call": {**call, "result": f"The tool failed: {outcome.message}"}}
            if outcome.created and outcome.child is not None:
                await deps.start_runs(db, [outcome.child])
            result = handoff_result(outcome.task)
            await tool_execution_service.settle(db, execution_id, result=result)
            await db.commit()
    deps.reporter.announce()
    task_ids = state.get("handoff_task_ids", [])
    task_id = str(result.get("taskId", ""))
    return {
        "call": {**call, "result": json.dumps(result, ensure_ascii=False)},
        "handoff_task_ids": task_ids if not task_id or task_id in task_ids else [*task_ids, task_id],
    }


def handoff_result(task: Task) -> dict[str, Any]:
    """What the model reads when a handoff is made (or, run again, what became of it)."""
    name, handle = task.to_bot_name or "your teammate", task.to_bot_handle or "teammate"
    if task.status == "failed":
        return {"taskId": str(task.id), "bot": f"@{handle}", "status": task.status, "note": task.error or "It failed."}
    return {
        "taskId": str(task.id),
        "bot": f"@{handle}",
        "status": task.status,
        "note": (
            f"Handed off to {name} (@{handle}). Their result will come back to you when they finish; "
            "you don't need to wait or check."
        ),
    }


def _execute_deps(deps: RunDeps, tools: toolset.Toolset) -> tool_pipeline.ExecuteDeps:
    return tool_pipeline.ExecuteDeps(
        sessionmaker=deps.sessionmaker,
        tools=tools,
        reporter=deps.reporter,
        run=deps.run_ref,
        timeout_seconds=deps.tool_timeout_seconds,
        access=deps.tool_access,
        connection_ids=tools.connection_ids,
    )


async def execute_tool(state: RunState, runtime: Runtime[RunDeps]) -> RunState:
    """Run the tool, at most once (the `tool_executions` record makes sure)."""
    deps = runtime.context
    call = state["call"]
    tools = await _toolset(deps)
    outcome = await tool_pipeline.execute(_execute_deps(deps, tools), uuid.UUID(call["executionId"]))
    update: RunState = {"call": {**call, "result": outcome.text, "failed": outcome.failed}}
    if outcome.tainted:
        update["tainted"] = True
    return update


def finish_call(state: RunState) -> RunState:
    """Give the model the tool's answer (or why it didn't run). Every call gets one: providers
    reject a conversation where a tool call has no result."""
    call = state["call"]
    text = call.get("result") or call.get("refusal") or "Not done."
    failed = bool(call.get("failed")) or call.get("decision") in ("deny", "invalid")
    failures = loop_guard.failures_in_a_row(state.get("failures_in_a_row", 0), failed=failed)
    turns = state.get("turns", [])
    if note := loop_guard.steering_note(turns, call["toolCallId"], failures):
        text = f"{text}\n\n{note}"
    answer = ToolMessage(content=text, tool_call_id=call["toolCallId"], name=call["tool"])
    approvals = state.get("approval_ids", [])
    if (approval_id := call.get("approvalId")) and approval_id not in approvals:
        approvals = [*approvals, approval_id]
    return {
        "turns": [*turns, message_to_dict(answer)],
        "call": {},
        "approval_ids": approvals,
        "failures_in_a_row": failures,
    }


def after_call(
    state: RunState,
) -> Literal["find_tools", "read_skill", "update_plan", "prepare_call", "run_reads", "save_progress", "call_model"]:
    if next_call := _next_call(state):
        return next_call
    return "save_progress" if state.get("handoff_task_ids") else "call_model"


async def save_progress(state: RunState, runtime: Runtime[RunDeps]) -> RunState:
    """Before pausing for tasks: (re)write the handoff message with every card of this step (a
    call after the first handoff may have added one). Writing it twice is harmless."""
    deps = runtime.context
    shown = state.get("shown_execution_ids", [])
    async with deps.sessionmaker() as db:
        await task_service.save_segment(
            db,
            run_id=deps.run_id,
            message_id=uuid.UUID(state["reply_message_id"]),
            reply_text=state.get("reply", ""),
            exclude_execution_ids=shown,
            plan=plan_part(plan) if (plan := state.get("plan")) else None,
        )
        now_shown = await tool_execution_service.execution_ids(db, deps.run_id)
        await db.commit()
    deps.reporter.announce()
    return {"shown_execution_ids": [*shown, *(id_ for id_ in now_shown if id_ not in shown)]}


def wait_for_tasks(state: RunState) -> RunState:
    """Pause until every task handed off in this step has ended. RULE: nothing else happens here
    (like `approval_gate`). The answer is `task_service.resume_answer`: the results, read next as
    other bots' output, and whether any child read outside text."""
    answer = interrupt({"taskIds": state.get("handoff_task_ids", [])})
    results = HumanMessage(content=results_text(list(answer.get("tasks", []))))
    return {
        "turns": [*state.get("turns", []), message_to_dict(results)],
        "handoff_task_ids": [],
        "reply": "",  # the next step writes a new message
        "reply_message_id": "",
        "tainted": state.get("tainted", False) or bool(answer.get("tainted")),
    }


async def save_reply(state: RunState, runtime: Runtime[RunDeps]) -> RunState:
    """Save the reply (with its event) and, in the same transaction, a queued run for each bot it
    @mentions (ADR 0009) with their jobs, or the "chain stopped" notice past the hop limit. Those
    runs wait for this run to finish (one run at a time per chat)."""
    deps = runtime.context
    async with deps.sessionmaker() as db:
        cards = await tool_execution_service.reply_cards(
            db, deps.run_id, exclude_execution_ids=state.get("shown_execution_ids", [])
        )
        if plan := state.get("plan"):  # its checklist goes first, as it showed live
            cards = [plan_part(plan), *cards]
        saved = await run_service.save_reply(
            db,
            run_id=deps.run_id,
            message_id=uuid.UUID(state["reply_message_id"]),
            text=state.get("reply", ""),
            settings=deps.settings,
            extra_parts=cards,
        )
        await deps.start_runs(db, saved.runs)
        await db.commit()
    deps.reporter.announce()
    return {}


async def remember(state: RunState, runtime: Runtime[RunDeps]) -> RunState:
    """Saving memories costs a model call, so it runs in the background and the reply isn't
    held up. Runs that read outside text (tainted) don't save memories (§9), and neither do
    bots with memory turned off, or runs another bot's message started (hop > 0, ADR 0009):
    memories come from talking with people, not from one bot's output steering another's."""
    deps = runtime.context
    if state.get("tainted") or state.get("hop", 0) > 0 or not state.get("memory_on", True):
        return {}
    # On when the run started: read the switch again, so turning it off applies at once.
    if not await _bot_memory_on(deps):
        return {}
    conversation = [
        {"role": "user", "content": _last_human_text(state)},
        {"role": "assistant", "content": state.get("reply", "")},
    ]
    deps.in_background(deps.memory.remember(_memory_scope(state, deps), conversation))
    return {}


def build_graph(checkpointer: BaseCheckpointSaver[Any]) -> CompiledStateGraph[RunState, RunDeps, RunState, RunState]:
    """Paused runs meet new code (ADR 0004 §8): add nodes, never rename or remove them."""
    graph = StateGraph(RunState, context_schema=RunDeps)
    graph.add_node("load_context", load_context)
    graph.add_node("recall", recall)
    graph.add_node("call_model", call_model)
    graph.add_node("prepare_call", prepare_call)
    graph.add_node("approval_gate", approval_gate)
    graph.add_node("recheck_call", recheck_call)  # added for paused runs: approval_gate now leads here
    graph.add_node("execute_tool", execute_tool)
    graph.add_node("finish_call", finish_call)
    graph.add_node("save_reply", save_reply)
    graph.add_node("remember", remember)
    graph.add_node("hand_off", hand_off)
    graph.add_node("save_progress", save_progress)
    graph.add_node("wait_for_tasks", wait_for_tasks)
    graph.add_node("find_tools", find_tools)  # on-demand tools (ADR 0024)
    graph.add_node("read_skill", read_skill)  # skills (ADR 0025)
    graph.add_node("update_plan", update_plan)  # visible plans
    graph.add_node("run_reads", run_reads)  # reads asked for together run at the same time
    graph.add_edge(START, "load_context")
    graph.add_edge("load_context", "recall")
    graph.add_edge("recall", "call_model")
    graph.add_conditional_edges("call_model", after_model)
    graph.add_conditional_edges("prepare_call", after_prepare)
    graph.add_conditional_edges("approval_gate", after_gate)
    graph.add_conditional_edges("recheck_call", after_recheck)
    graph.add_edge("execute_tool", "finish_call")
    graph.add_edge("hand_off", "finish_call")
    graph.add_edge("save_progress", "wait_for_tasks")
    graph.add_edge("wait_for_tasks", "call_model")
    graph.add_conditional_edges("finish_call", after_call)
    graph.add_conditional_edges("find_tools", after_call)
    graph.add_conditional_edges("read_skill", after_call)
    graph.add_conditional_edges("update_plan", after_call)
    graph.add_conditional_edges("run_reads", after_reads)
    graph.add_edge("save_reply", "remember")
    graph.add_edge("remember", END)
    return graph.compile(checkpointer=checkpointer)
