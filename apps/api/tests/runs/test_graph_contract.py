"""The run graph's contract with paused runs (ADR 0004 §8). A run waiting for an approval or for its
teammates is saved with the name of the node it stopped at, and resumes there days later, under
whatever code runs by then. So a node, once shipped, is never renamed or removed: new code may
only add nodes, and each new one joins this list."""

from langgraph.checkpoint.memory import InMemorySaver

from src.runtime.graph.build import build_graph

SHIPPED_NODES = frozenset(
    {
        "load_context",
        "recall",
        "call_model",
        "prepare_call",
        "approval_gate",
        "recheck_call",
        "execute_tool",
        "finish_call",
        "save_reply",
        "remember",
        "hand_off",
        "save_progress",
        "wait_for_tasks",
        "find_tools",
        "read_skill",
        "read_result",
        "update_plan",
        "run_reads",
        "desktop_turn",
        "stopped_at_limit",
        "check_answer",
        "start_helpers",
        "helper",
        "helpers_done",
        "end_quietly",
        "next_round",
        "suggest_lesson",
    }
)


def _nodes() -> set[str]:
    return set(build_graph(InMemorySaver()).nodes) - {"__start__"}


def test_every_shipped_node_is_still_in_the_graph() -> None:
    missing = SHIPPED_NODES - _nodes()
    assert not missing, f"Paused runs resume at these nodes, so never rename or remove them: {sorted(missing)}"


def test_a_new_node_joins_the_shipped_list() -> None:
    new = _nodes() - SHIPPED_NODES
    assert not new, f"Add {sorted(new)} to SHIPPED_NODES: once shipped, a node stays."
