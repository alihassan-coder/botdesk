"""The end of a run: its reply saved (and the bots it mentions started), then memories."""

import uuid

from langgraph.runtime import Runtime

from src.runtime.graph.context import _bot_memory_on, _last_human_text, _memory_scope
from src.runtime.graph.deps import RunDeps
from src.runtime.graph.state import RunState
from src.runtime.plans import plan_part
from src.services import (
    run_service,
    tool_execution_service,
)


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
            receipt=state.get("receipt"),
            start_mentioned=not state.get("stopped", False),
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
