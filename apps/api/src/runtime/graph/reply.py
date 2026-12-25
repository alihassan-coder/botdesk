"""The end of a run: its reply saved (and the bots it mentions started), then memories."""

import uuid
from typing import Any

from langgraph.runtime import Runtime
from sqlalchemy.ext.asyncio import AsyncSession

from src.runtime.graph.context import _bot_memory_on, _last_human_text, _memory_scope
from src.runtime.graph.deps import RunDeps
from src.runtime.graph.state import RunState
from src.runtime.plans import plan_part
from src.runtime.work_digest import Call, digest
from src.services import (
    run_service,
    tool_execution_service,
)


async def _work_digest(db: AsyncSession, deps: RunDeps) -> dict[str, Any] | None:
    """What this run's tools did and found, kept short with its reply for the bot's next runs."""
    calls = []
    for call in await tool_execution_service.of_run(db, deps.run_id):
        tool = deps.registry.get(call.tool_name)  # None: an MCP server's, or one no longer here
        calls.append(
            Call(
                tool=call.tool_name,
                args=call.args,
                status=call.status,
                result=call.result,
                error=call.error,
                outside=tool is None or tool.spec.untrusted_output,
                gives_addresses=tool is not None and tool.spec.gives_addresses,
            )
        )
    return digest(calls)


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
        if waited := state.get("waited"):
            cards = [*cards, waited]
        saved = await run_service.save_reply(
            db,
            run_id=deps.run_id,
            message_id=uuid.UUID(state["reply_message_id"]),
            text=state.get("reply", ""),
            settings=deps.settings,
            extra_parts=cards,
            work=await _work_digest(db, deps),
            limit_stop=state.get("limit_stop"),
            receipt=state.get("receipt"),
            start_mentioned=not state.get("stopped", False),
        )
        await deps.start_runs(db, saved.runs)
        await db.commit()
    deps.reporter.announce()
    return {}


async def remember(state: RunState, runtime: Runtime[RunDeps]) -> RunState:
    """Saving memories costs a model call, so it runs in the background and the reply isn't
    held up. Bots with memory turned off save none, and neither do runs another bot's message
    started (hop > 0, ADR 0009): memories come from talking with people, not from one bot's
    output steering another's.

    A run that read outside text (tainted) saves only from what the person wrote (ADR 0045): its
    reply may carry an email's or a page's words, and a memory would bring them back, unmarked, into
    every later run. A routine's or an event's text isn't a person's message."""
    deps = runtime.context
    if state.get("hop", 0) > 0 or not state.get("memory_on", True) or state.get("remembered"):
        return {}
    if state["history"][-1].get("authorType") == "system":  # its own note (a follow-up): nobody said that
        return {}
    only_their_words = state.get("tainted", False)
    if only_their_words and not state["history"][-1].get("fromPerson"):
        return {}
    # On when the run started: read the switch again, so turning it off applies at once.
    if not await _bot_memory_on(deps):
        return {}
    conversation = [{"role": "user", "content": _last_human_text(state)}]
    if not only_their_words:
        conversation.append({"role": "assistant", "content": state.get("reply", "")})
    deps.in_background(deps.memory.remember(_memory_scope(state, deps), conversation))
    return {"remembered": True}
