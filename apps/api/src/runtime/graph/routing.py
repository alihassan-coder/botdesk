"""Where the run goes after each node: the next tool call, the model again, or the reply."""

from typing import Any, Literal

from langgraph.types import Send

from src.models.desktop import is_local_agent_model
from src.plugins.team import HANDOFF_TOOL
from src.plugins.web import WEB_HELPERS
from src.runtime import tool_search
from src.runtime.graph.correcting import is_correcting
from src.runtime.graph.rounds import NEXT_ROUND
from src.runtime.graph.state import RunState
from src.runtime.lesson_tool import TELL_LESSON
from src.runtime.plans import UPDATE_PLAN
from src.runtime.read_result import READ_RESULT
from src.runtime.skills import READ_SKILL


def _next_call(
    state: RunState,
) -> (
    Literal["find_tools", "read_skill", "read_result", "update_plan", "suggest_lesson", "prepare_call", "run_reads"]
    | None
):
    """Where the next pending tool call goes: `find_tools` and `read_skill` are answered by their own nodes
    (`read_skill` only for a bot with skills: for any other bot it's a tool it doesn't have). Two or more
    tool calls in a row go to `run_reads` first, which runs the reads among them at the same time.

    Never anywhere while the answer is sent back: then the bot corrects its words and nothing else
    (`correcting.py`), whatever a checkpoint holds."""
    pending = state.get("pending_calls")
    if not pending or is_correcting(state):
        return None
    route = _route_of(pending[0], state)
    if route == "prepare_call" and len(pending) > 1 and _route_of(pending[1], state) == "prepare_call":
        return "run_reads"
    return route


def _route_of(
    call: dict[str, Any], state: RunState
) -> Literal["find_tools", "read_skill", "read_result", "update_plan", "suggest_lesson", "prepare_call"]:
    name = call["name"]
    if name == tool_search.FIND_TOOLS:
        return "find_tools"
    if name == READ_SKILL and state.get("skills"):
        return "read_skill"
    if name == READ_RESULT:
        return "read_result"
    if name == UPDATE_PLAN:
        return "update_plan"
    if name == TELL_LESSON:
        return "suggest_lesson"
    return "prepare_call"


def after_recall(state: RunState) -> Literal["desktop_turn", "call_model"]:
    """A bot that works through a local agent hands its step to the requester's desktop (ADR 0033)."""
    return "desktop_turn" if is_local_agent_model(state.get("model_id", "")) else "call_model"


def after_desktop_turn(state: RunState) -> Literal["check_answer", "call_model", "end_quietly"]:
    """The local agent answered (the run's model is still the agent), or the backup model takes the step."""
    if state.get("quiet"):
        return "end_quietly"
    return "check_answer" if is_local_agent_model(state.get("model_id", "")) else "call_model"


def after_model(
    state: RunState,
) -> Literal[
    "find_tools",
    "read_skill",
    "read_result",
    "update_plan",
    "suggest_lesson",
    "prepare_call",
    "run_reads",
    "call_model",
    "check_answer",
    "next_round",
]:
    if state.get("next_round"):
        return NEXT_ROUND
    return _next_call(state) or ("call_model" if state.get("answer_again") else "check_answer")


def after_check(state: RunState) -> Literal["call_model", "save_reply"]:
    """The checker found something and the bot gets one chance to correct its words (ADR 0041), or it's saved."""
    return "call_model" if is_correcting(state) else "save_reply"


def after_remember(state: RunState) -> Literal["stopped_at_limit", "__end__"]:
    """A run that stopped at its limit waits for Continue; any other is done."""
    return "stopped_at_limit" if state.get("limit_stop") else "__end__"


def after_quiet(state: RunState) -> Literal["check_answer", "call_model", "__end__"]:
    """Over without a message, unless there's something to tell after all (`quiet_end`)."""
    if state.get("quiet"):
        return "__end__"
    return "check_answer" if is_local_agent_model(state.get("model_id", "")) else "call_model"


AfterCall = Literal[
    "find_tools",
    "read_skill",
    "read_result",
    "update_plan",
    "suggest_lesson",
    "prepare_call",
    "run_reads",
    "save_progress",
    "end_quietly",
    "call_model",
]


def after_reads(state: RunState) -> AfterCall:
    return after_call(state) if state.get("read_together") else "prepare_call"


def _runs_in(state: RunState) -> Literal["hand_off", "start_helpers", "execute_tool"]:
    """The node that does the call: two tools are the graph's own."""
    tool = state["call"].get("tool")
    return "hand_off" if tool == HANDOFF_TOOL else "start_helpers" if tool == WEB_HELPERS else "execute_tool"


def after_prepare(
    state: RunState,
) -> Literal["hand_off", "start_helpers", "execute_tool", "approval_gate", "finish_call"]:
    decision = state["call"]["decision"]
    if decision == "auto":
        return _runs_in(state)
    if decision == "ask":
        return "approval_gate"
    return "finish_call"


def after_gate(state: RunState) -> Literal["recheck_call", "finish_call"]:
    return "recheck_call" if state["call"]["decision"] == "approved" else "finish_call"


def after_recheck(state: RunState) -> Literal["hand_off", "start_helpers", "execute_tool", "finish_call"]:
    return _runs_in(state) if state["call"]["decision"] == "approved" else "finish_call"


def to_helpers(state: RunState) -> list[Send] | Literal["finish_call"]:
    """Each helper gets a step of its own, and they run at the same time (ADR 0047). None to send out: the
    call was refused, and the bot is told why."""
    return [Send("helper", job) for job in state.get("helper_jobs") or []] or "finish_call"


def after_call(state: RunState) -> AfterCall:
    if next_call := _next_call(state):
        return next_call
    if state.get("handoff_task_ids"):
        return "save_progress"
    return "end_quietly" if state.get("quiet") else "call_model"
