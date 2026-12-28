"""The run's context: the chat, the bot and its memory, loaded at the start and read again where a
change must apply mid-run (the bot as it is now, its tools, its security level)."""

import logging
import uuid
from typing import Any

from langchain_core.messages import AIMessage, ToolMessage, messages_from_dict
from langgraph.runtime import Runtime
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import utcnow
from src.models.bot import Bot, SecurityLevel
from src.models.desktop import is_local_agent_model
from src.plugins.core import CORE_PLUGIN_IDS
from src.runtime import tool_search, toolset
from src.runtime.addresses import GivenAddresses
from src.runtime.chat_model import NO_MODEL, PLAN_NOT_STARTED, ModelUnavailable
from src.runtime.graph.deps import RunDeps
from src.runtime.graph.errors import NoModel
from src.runtime.graph.state import RunState
from src.runtime.lessons import Taught
from src.runtime.limits import GIVEN_ADDRESS_LIMIT
from src.runtime.memory import MemoryScope
from src.runtime.policy import LEVELS, looser_than
from src.runtime.prompt import (
    HistoryLine,
    TaskBrief,
    Teammate,
)
from src.runtime.skills import SkillCard
from src.runtime.tool_pipeline import Openings
from src.runtime.work_digest import links_of
from src.services import (
    lesson_service,
    run_service,
    skill_service,
    tool_execution_service,
)
from src.services.default_model import LocalAgents

logger = logging.getLogger(__name__)

FROM_PERSON = "from_person"  # marks a turn holding a message a person sent while the run worked


async def _toolset(deps: RunDeps) -> toolset.Toolset:
    """The tools this run may use now, from the bot's bindings. Read fresh in every node that
    uses tools, so a tool unbound (or an account disconnected) mid-run is refused on resume."""
    async with deps.sessionmaker() as db:
        return await toolset.load(db, deps.registry, deps.run_id, deps.mcp, settings=deps.settings)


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
            work=line.get("work"),
        )
        for line in state["history"]
    ]


def _openings(state: RunState, deps: RunDeps) -> Openings:
    """The web addresses this run was given, in the order things happened (ADR 0037): by people in this chat,
    by the open web in the bot's earlier replies and in this run, and how many more of the open web's it may
    open without asking. Never by another bot, a routine, an event, or a tool that reads an account or files."""
    given = GivenAddresses(link for line in state["history"] for link in links_of(line.get("work")))
    for line in state["history"]:
        if line.get("fromPerson"):  # missing in old checkpoints: nothing is given, so it asks
            given.by_a_person(str(line["text"]))
    for turn in messages_from_dict(state.get("turns", [])):
        if isinstance(turn, AIMessage):
            for call in turn.tool_calls:
                given.asked_by_the_bot(call["args"])
        elif isinstance(turn, ToolMessage):
            tool = deps.registry.get(turn.name or "")
            if tool is not None and tool.spec.gives_addresses:
                given.in_a_result(turn.text)
        elif turn.additional_kwargs.get(FROM_PERSON):
            given.by_a_person(turn.text)
    return Openings(given, left=GIVEN_ADDRESS_LIMIT - state.get("given_opened", 0))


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
    (`backup_model_id` emptied) keeps it, unless someone has since changed the bot's models. A local agent
    only ever takes a run's first step (ADR 0033): a run already going when its bot moves to one carries
    on with the new backup, or with the model it has."""
    configured = [now.model_id, now.backup_model_id]  # an empty model: the caller fills in the default
    loaded = state.get("configured_models") or [state["model_id"], state.get("backup_model_id") or ""]
    if configured != loaded:
        if is_local_agent_model(now.model_id):
            return now.backup_model_id or state["model_id"], ""
        return now.model_id, now.backup_model_id
    return state["model_id"], state.get("backup_model_id") or ""


async def models_to_start_with(deps: RunDeps, model_id: str, backup: str, *, their_plan_too: bool) -> tuple[str, str]:
    """The model a run starts with, and its backup. `their_plan_too`: a plan of the person's own that nobody chose. It
    never starts for a webhook, an event, a routine or another bot, nor on the word of text from outside."""
    return await _or_default(deps, model_id, backup, local_agents="any" if their_plan_too else "chosen")


async def _or_default(deps: RunDeps, model_id: str, backup: str, *, local_agents: LocalAgents) -> tuple[str, str]:
    """The model to use and its backup: the bot's own, else the default for whoever asked (with
    `local_agents` of theirs), else the backup alone. Fails the run when there's nothing."""
    if model_id:
        return model_id, backup
    try:
        if default := await deps.default_model(local_agents):
            return default, backup
    except ModelUnavailable as error:
        if not backup:
            raise NoModel(str(error), error.code) from error
    if backup:
        return backup, ""
    plan_not_started = local_agents == "chosen" and await deps.default_model("any")
    raise NoModel(PLAN_NOT_STARTED if plan_not_started else NO_MODEL)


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
        taught = await lesson_service.taught(db, runtime.context.bot_id, context.member_id)
    model_id, backup = await models_to_start_with(
        runtime.context,
        context.model_id,
        context.backup_model_id or "",
        their_plan_too=context.asked_by_person and not context.tainted,
    )
    return {
        "bot_name": context.bot_name,
        "instructions": context.instructions,
        "model_id": model_id,
        "backup_model_id": backup,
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
        "timezone": context.timezone,
        "history": [
            {
                "fromThisBot": line.from_this_bot,
                "text": line.text,
                "authorType": line.author_type,
                "author": line.author,
                "messageId": str(line.message_id) if line.message_id else "",
                "fromPerson": line.from_person,
                # Only its own work: another bot's tools and accounts aren't this one's to use.
                **({"work": line.work} if line.work and line.from_this_bot else {}),
            }
            for line in context.history
        ],
        "turns": [],
        "pending_calls": [],
        "approval_ids": [],
        "most_used_tools": most_used,
        "skills": [{"name": skill.name, "description": skill.description} for skill in skills],
        "taught": {"everyone": list(taught.everyone), "own": list(taught.own)},
    }


def _taught(state: RunState) -> Taught:
    kept = state.get("taught") or {}
    return Taught(everyone=kept.get("everyone", []), own=kept.get("own", []))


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


def _trigger_text(state: RunState) -> str:
    """The message that started the run, whoever wrote it: what its first call's tools are matched to.
    (Only for choosing among the bot's own tools; another bot's message is still never an instruction.)"""
    history = state.get("history") or []
    return str(history[-1]["text"]) if history else ""


def _a_person_asked(state: RunState) -> bool:
    """A person's message started the run (not another bot's, a routine's or an app's)."""
    history = state.get("history") or []
    return bool(history and history[-1].get("fromPerson"))


def _skill_cards(state: RunState) -> list[SkillCard]:
    return [
        SkillCard(name=str(skill.get("name", "")), description=str(skill.get("description", "")))
        for skill in state.get("skills") or []
    ]
