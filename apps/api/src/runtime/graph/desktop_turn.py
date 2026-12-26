"""A model step done by a local agent on the requester's own computer (ADR 0033, local-agents contract).

`desktop_turn` runs where `call_model` would when the run's model is `desktop:<agent>/<model>`. It hands
the step to one of the requester's desktops as a local turn and pauses the run (`interrupt`, so the run is
`waiting_desktop` and no worker waits). When the turn ends, the run resumes here and reads how it ended:
its reply goes on to `save_reply` as any model's would; a failed or expired turn hands the step to the
bot's backup model, or the one its requester chose meanwhile (`call_model`), or fails the run; a cancelled one
stops it. How long the turn waits, and for what, isn't this node's business (ADR 0040).

Safe to run again (as every node): the run has one turn, found again by its run id.
"""

import uuid

from langchain_core.messages import HumanMessage, message_to_dict
from langgraph.runtime import Runtime
from langgraph.types import interrupt

from src.models import Run
from src.models.desktop import OPEN_TURN_STATES, parse_local_agent_model
from src.runtime.graph.context import _task_brief, _taught
from src.runtime.graph.deps import RunDeps
from src.runtime.graph.errors import LocalAgentUnavailable, RunError, RunStopped
from src.runtime.graph.state import RunState
from src.runtime.local_prompt import TurnContext, TurnLine, taken_over_text
from src.services import local_turn_record, local_turn_service, run_service


async def desktop_turn(state: RunState, runtime: Runtime[RunDeps]) -> RunState:
    deps = runtime.context
    async with deps.sessionmaker() as db:
        turn = await local_turn_service.turn_of_run(db, deps.run_id)
    message_id = state.get("reply_message_id") or str(uuid.uuid4())
    if turn is None:
        async with deps.sessionmaker() as db:
            step = await run_service.start_step(db, deps.run_id)  # a step, as the model's would be
        if step.stop_requested:
            raise RunStopped
        local = parse_local_agent_model(state["model_id"])
        if local is None:  # not an agent we know (any more): as if no desktop had it
            return _without_a_desktop(state, message_id, f"{state['model_id']} isn't a local agent we know.")
        async with deps.sessionmaker() as db:
            handed = await local_turn_service.hand_over(
                db,
                run_id=deps.run_id,
                local=local,
                history=_lines(state),
                reply_message_id=uuid.UUID(message_id),
                context=TurnContext(
                    memories=state.get("memories", []),
                    summary=state.get("summary"),
                    task=_task_brief(state),
                    taught=_taught(state),
                ),
            )
            await db.commit()
        if isinstance(handed, local_turn_service.NoDesktop):
            return _without_a_desktop(state, message_id, handed.reason)
        turn = handed
        deps.reporter.announce()
        if turn.desktop_id:
            deps.reporter.bus.announce(turn.desktop_id)
    while turn.state in OPEN_TURN_STATES:
        # Paused until the turn ends (`waiting_desktop`); then the run resumes here and reads it again.
        interrupt({"localTurnId": str(turn.id)})
        async with deps.sessionmaker() as db:
            found = await local_turn_service.turn_of_run(db, deps.run_id)
        if found is None:
            raise RunError("This run's local turn is gone.")
        turn = found
    async with deps.sessionmaker() as db:
        result = await local_turn_service.result_of(db, deps.run_id)
        run = await db.get(Run, deps.run_id)
    assert result is not None  # the turn has ended
    if result.state == "cancelled":
        raise RunStopped
    message_id = str(turn.reply_message_id)
    if result.state != "succeeded":
        reason = result.error or "The local agent couldn't finish."
        state = await _with_backup(state, deps, chosen=result.switched_to)
        # Never taken is as if there were no desktop. Else the backup hears what was already done.
        backup = _without_a_desktop(state, message_id, reason, failed=result.state != "expired")
        async with deps.sessionmaker() as db:
            done = await local_turn_record.already_done(db, deps.run_id)
        if done:
            note = HumanMessage(content=taken_over_text(reason, done))
            backup["turns"] = [*state.get("turns", []), message_to_dict(note)]
        backup["tainted"] = state.get("tainted", False) or result.tainted
        backup["waited"] = result.waited
        return backup
    return {
        "reply": result.reply,
        "reply_message_id": message_id,
        "tainted": state.get("tainted", False) or result.tainted,
        "plan": result.plan,
        "waited": result.waited,
        "quiet": run is not None and run.quiet,  # it came back and found nothing new (ADR 0054)
    }


async def _with_backup(state: RunState, deps: RunDeps, *, chosen: str | None) -> RunState:
    """The model that takes over: the one its requester `chosen` for this turn, else the bot's backup as it is
    now (a turn can wait for a day: someone may have set one, or taken it away)."""
    if chosen:
        return {**state, "backup_model_id": chosen}
    async with deps.sessionmaker() as db:
        now = await run_service.bot_now(db, deps.run_id)
    return {**state, "backup_model_id": now.backup_model_id} if now else state


def _without_a_desktop(state: RunState, message_id: str, reason: str, *, failed: bool = False) -> RunState:
    """No desktop did the step: the backup model does it (and the rest of the run), or the run fails with
    `reason` (`local_agent_unavailable` unless a desktop tried and `failed`)."""
    backup = state.get("backup_model_id") or ""
    if not backup:
        raise RunError(reason) if failed else LocalAgentUnavailable(reason)
    return {"model_id": backup, "backup_model_id": "", "reply_message_id": message_id}


def _lines(state: RunState) -> list[TurnLine]:
    return [
        TurnLine(
            message_id=str(line.get("messageId", "")),
            author_type=str(line.get("authorType", "user")),
            author=str(line.get("author", "")),
            text=str(line["text"]),
        )
        for line in state["history"]
    ]
