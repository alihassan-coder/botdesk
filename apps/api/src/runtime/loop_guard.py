"""The loop guard: notices a bot going round in circles and says so in the tool's answer, so the
model changes approach instead of spending its steps. Two signs: the same call (tool and arguments)
three times in a row, whose answer won't change, and three calls in a row that failed. The note joins
the answer the model reads (never the chat), and the run carries on: the step limit still ends it."""

import json
from collections.abc import Mapping, Sequence
from typing import Any

IN_A_ROW = 3
REPEATED = "the same call 3 times in a row"
_REPEATED_NOTE = (
    f"[BotDesk] You've made {REPEATED}. If its answer isn't changing, stop: use what you have, try "
    "another way, or tell the people in the chat what's in the way."
)
_FAILED_NOTE = (
    f"[BotDesk] {IN_A_ROW} tool calls in a row failed. Before trying again, work out why: check the "
    "arguments, try another tool, or tell the people in the chat what's in the way."
)


def failures_in_a_row(before: int, *, failed: bool) -> int:
    """The run's count of failed calls in a row, after one more call."""
    return before + 1 if failed else 0


def steering_note(turns: Sequence[Mapping[str, Any]], tool_call_id: str, failures: int) -> str | None:
    """What to add to this call's answer, if anything. `turns` are the run's messages (as dicts) up to
    the model's message that made the call; `failures` counts this call."""
    if _repeats(turns, tool_call_id) >= IN_A_ROW:
        return _REPEATED_NOTE
    if failures >= IN_A_ROW:
        return _FAILED_NOTE
    return None


def _repeats(turns: Sequence[Mapping[str, Any]], tool_call_id: str) -> int:
    """How many calls in a row, ending with this one, were this very call."""
    calls = [
        (call.get("id"), call.get("name"), json.dumps(call.get("args") or {}, sort_keys=True))
        for turn in turns
        if turn.get("type") == "ai"
        for call in turn.get("data", {}).get("tool_calls") or []
    ]
    # The last call with this id: some providers reuse ids ("call_0") from one step to the next.
    at = next((i for i in reversed(range(len(calls))) if calls[i][0] == tool_call_id), None)
    if at is None:
        return 0
    _, name, args = calls[at]
    count = 0
    for _, earlier_name, earlier_args in reversed(calls[: at + 1]):
        if (earlier_name, earlier_args) != (name, args):
            break
        count += 1
    return count
