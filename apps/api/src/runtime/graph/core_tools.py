"""Tools answered inside the graph, not by the tool pipeline: they change nothing and need no
approval (find_tools, read_skill, read_result, update_plan, suggest_lesson)."""

from langchain_core.messages import (
    ToolMessage,
    message_to_dict,
)
from langgraph.runtime import Runtime

from src.runtime import read_result as read_results
from src.runtime import tool_search
from src.runtime.graph.context import _skill_cards, _toolset
from src.runtime.graph.deps import RunDeps
from src.runtime.graph.state import RunState
from src.runtime.graph.tool_offer import _matching_names
from src.runtime.lesson_tool import TELL_LESSON, pass_on
from src.runtime.plans import UPDATE_PLAN, plan_part, plan_steps, updated_text
from src.runtime.skills import READ_SKILL, not_found_text, read_text
from src.services import (
    skill_service,
)


async def find_tools(state: RunState, runtime: Runtime[RunDeps]) -> RunState:
    """`find_tools` (ADR 0024): look the bot's other tools up by what it needs, and offer the matches
    from the next call on. It changes nothing in the world and only ever lists tools the bot already
    has, so no approval and no tool record; every tool it finds still meets the policy when called."""
    first, *rest = state["pending_calls"]
    query = str((first.get("args") or {}).get("query", ""))
    tools = await _toolset(runtime.context)
    found = list(state.get("found_tools") or [])
    names = _matching_names(state, tools, query, found=found, limit=tool_search.FOUND_PER_SEARCH)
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


async def read_result(state: RunState, runtime: Runtime[RunDeps]) -> RunState:
    """`read_result`: more of a long result of this run. What came from outside is labelled so again; the run
    has been tainted since it was first given."""
    first, *rest = state["pending_calls"]
    tools = await _toolset(runtime.context)
    async with runtime.context.sessionmaker() as db:
        content, _ = await read_results.read(db, runtime.context.run_id, tools, first.get("args") or {})
    answer = ToolMessage(content=content, tool_call_id=first["id"], name=read_results.READ_RESULT)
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


async def suggest_lesson(state: RunState, runtime: Runtime[RunDeps]) -> RunState:
    """`suggest_lesson` (ADR 0062): a person told the bot how to work from now on. Kept until the run ends; then
    BotDesk asks them. Only words they really wrote are taken."""
    first, *rest = state["pending_calls"]
    async with runtime.context.sessionmaker() as db:
        content, _ = await pass_on(db, runtime.context.run_id, first.get("args") or {})
        await db.commit()
    answer = ToolMessage(content=content, tool_call_id=first["id"], name=TELL_LESSON)
    return {"pending_calls": rest, "turns": [*state.get("turns", []), message_to_dict(answer)]}
