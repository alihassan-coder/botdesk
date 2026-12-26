"""A run as a LangGraph graph (agents-and-plugins.md §4, handoffs ADR 0014):

    load_context → recall ─┬─ (a local agent) desktop_turn ─┬─ it answered ─→ check_answer
                           │                                └─ no desktop could ─→ call_model (the backup)
                           └─ call_model ─┬─ no tool calls ─→ check_answer ─→ save_reply → remember
                                          │                        └─ a real problem, once ─→ call_model (no tools)
                                          └─ tool calls ─→ prepare_call ─┬─ team.handoff ─→ hand_off ─┐
                                  (web.helpers) start_helpers ⇉ helper ⇉ helpers_done ───┤
                                                                         ├─ auto ──→ execute_tool ────┤
                                                                         ├─ ask ───→ approval_gate ───┤
                                                                         └─ deny ─────────────────────┤
                                                        finish_call ←─────────────────────────────────┘
                     (calls left) → prepare_call
                     (none left, tasks handed off) → save_progress → wait_for_tasks → call_model
                     (none left) → call_model
                     (none left, a check that found nothing new) → end_quietly
                     (at the limit) call_model answers with what it has → save_reply → remember →
                        stopped_at_limit ─(Continue)→ call_model
                     (at the limit, its plan unfinished) → next_round → call_model

Tool calls are handled one at a time (ADR 0004 §7), except reads the model asked for together:
`run_reads` runs those at the same time first (`tool_calls.py`). Helpers (ADR 0047) are one step of the
graph each, side by side, so each one's finding is saved as it ends. A step that handed off tasks ends with the
run paused in `wait_for_tasks` (an `interrupt`, like `approval_gate`) until every task has ended;
then the model reads their results and goes on, writing a new message. The checkpointer saves the state after
every node, keyed by the run id. Each node is safe to run twice (§4.1): when a paused run
resumes, `approval_gate` starts again from its first line, which is why it does nothing but
pause. Side effects happen only in `execute_tool`, after the decision is saved. A bot that works through a
local agent (ADR 0033) has its step done on the requester's computer: `desktop_turn` pauses the run until
the desktop ends the turn, like `approval_gate` does for a person.
"""

from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from src.runtime.graph.check_step import CHECK_NODE, check_answer
from src.runtime.graph.context import load_context, recall
from src.runtime.graph.core_tools import find_tools, read_result, read_skill, suggest_lesson, update_plan
from src.runtime.graph.deps import RunDeps
from src.runtime.graph.desktop_turn import desktop_turn
from src.runtime.graph.handoffs import hand_off, save_progress, wait_for_tasks
from src.runtime.graph.helpers import helper, helpers_done, start_helpers
from src.runtime.graph.limit_stop import stopped_at_limit
from src.runtime.graph.model_step import call_model
from src.runtime.graph.quiet_end import end_quietly
from src.runtime.graph.reply import remember, save_reply
from src.runtime.graph.rounds import NEXT_ROUND, next_round
from src.runtime.graph.routing import (
    after_call,
    after_check,
    after_desktop_turn,
    after_gate,
    after_model,
    after_prepare,
    after_quiet,
    after_reads,
    after_recall,
    after_recheck,
    after_remember,
    to_helpers,
)
from src.runtime.graph.state import RunState
from src.runtime.graph.tool_calls import approval_gate, execute_tool, finish_call, prepare_call, recheck_call, run_reads
from src.runtime.helpers import HelperJob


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
    graph.add_node("read_result", read_result)  # the rest of a long tool result
    graph.add_node("update_plan", update_plan)  # visible plans
    graph.add_node("suggest_lesson", suggest_lesson)  # a person's "from now on…" (ADR 0062)
    graph.add_node("run_reads", run_reads)  # reads asked for together run at the same time
    graph.add_node("desktop_turn", desktop_turn)  # local agents (ADR 0033)
    graph.add_node("stopped_at_limit", stopped_at_limit)  # answered at its limit: waits for Continue
    graph.add_node(CHECK_NODE, check_answer)  # another AI looks at the work (ADR 0041)
    graph.add_node("start_helpers", start_helpers)  # helpers (ADR 0047)
    graph.add_node("helper", helper, input_schema=HelperJob)
    graph.add_node("helpers_done", helpers_done)
    graph.add_node("end_quietly", end_quietly)  # a check that found nothing new (ADR 0054)
    graph.add_node(NEXT_ROUND, next_round)  # goes on by itself at its limit (ADR 0054)
    graph.add_edge(START, "load_context")
    graph.add_edge("load_context", "recall")
    graph.add_conditional_edges("recall", after_recall)
    graph.add_conditional_edges("desktop_turn", after_desktop_turn)
    graph.add_conditional_edges("call_model", after_model)
    graph.add_conditional_edges("prepare_call", after_prepare)
    graph.add_conditional_edges("approval_gate", after_gate)
    graph.add_conditional_edges("recheck_call", after_recheck)
    graph.add_edge("execute_tool", "finish_call")
    graph.add_edge("hand_off", "finish_call")
    graph.add_conditional_edges("start_helpers", to_helpers, ["helper", "finish_call"])
    graph.add_edge("helper", "helpers_done")
    graph.add_edge("helpers_done", "finish_call")
    graph.add_edge("save_progress", "wait_for_tasks")
    graph.add_edge("wait_for_tasks", "call_model")
    graph.add_conditional_edges("finish_call", after_call)
    graph.add_conditional_edges("find_tools", after_call)
    graph.add_conditional_edges("read_skill", after_call)
    graph.add_conditional_edges("read_result", after_call)
    graph.add_conditional_edges("update_plan", after_call)
    graph.add_conditional_edges("suggest_lesson", after_call)
    graph.add_conditional_edges("run_reads", after_reads)
    graph.add_conditional_edges(CHECK_NODE, after_check)
    graph.add_conditional_edges("end_quietly", after_quiet)
    graph.add_edge("save_reply", "remember")
    graph.add_conditional_edges("remember", after_remember)
    graph.add_edge("stopped_at_limit", "call_model")
    graph.add_edge(NEXT_ROUND, "call_model")
    return graph.compile(checkpointer=checkpointer)
