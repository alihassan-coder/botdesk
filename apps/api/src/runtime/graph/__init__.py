"""A run as a LangGraph graph: what the runner and the rest of the app use. The parts live in their
own modules (`build` puts them together, with the diagram):

- `state`, `deps`, `errors`: what a run keeps, is given, and why it stops early;
- `context`: the chat, the bot and its memory (read again where a change must apply mid-run);
- `model_step`, `model_call`, `tool_offer`: one model step, talking to the model, which tools it's offered;
- `tool_calls`, `core_tools`, `handoffs`: tool calls through the pipeline, tools answered in the graph,
  tasks handed to teammates;
- `desktop_turn`: a model step done by a local agent on the requester's computer (ADR 0033);
- `check_step`: another AI looks at the answer before it's saved, and the reply's receipt (ADR 0041);
- `reply`, `routing`: the end of a run, and where it goes after each node.
"""

from src.runtime.graph.build import build_graph
from src.runtime.graph.deps import RunDeps
from src.runtime.graph.errors import BudgetReached, LimitReached, ModelCallFailed, RunError, RunStopped
from src.runtime.graph.model_call import Streamed, TokensUsed, usage_of
from src.runtime.graph.model_step import ANSWER_REMINDER, FREE_STEPS, FREE_TOOLS, STEP_SEPARATOR
from src.runtime.graph.state import CallState, RunState

__all__ = [
    "ANSWER_REMINDER",
    "FREE_STEPS",
    "FREE_TOOLS",
    "STEP_SEPARATOR",
    "BudgetReached",
    "CallState",
    "LimitReached",
    "ModelCallFailed",
    "RunDeps",
    "RunError",
    "RunState",
    "RunStopped",
    "Streamed",
    "TokensUsed",
    "build_graph",
    "usage_of",
]
