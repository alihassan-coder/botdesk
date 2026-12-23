"""An id of its own for every tool call of a run.

A run finds a call it met before by its id (`tool_executions`: `run_id` + `tool_call_id`), so nothing is done twice
after a crash. But not every AI company's ids are unique: some say "call_0" again in the next step, or twice in one
answer, or nothing at all. Such a call would get an earlier one's answer without running. So the moment an answer
joins the run, those calls get a new id; the run keeps the answer with it, so a step done again finds the same one.
"""

import uuid
from collections.abc import Sequence
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage

LONGEST_ID = 120  # what `tool_executions.tool_call_id` holds


def with_own_ids(answer: AIMessage, before: Sequence[BaseMessage]) -> AIMessage:
    """`answer`, each of its calls with an id that no other call has: not in it, and not in the messages `before`."""
    taken = {call["id"] for message in before if isinstance(message, AIMessage) for call in message.tool_calls}
    ids: list[str] = []
    for call in answer.tool_calls:
        theirs = call["id"]
        if not theirs or theirs in taken or len(theirs) > LONGEST_ID:
            theirs = f"call_{uuid.uuid4().hex[:24]}"  # as OpenAI writes them; the strictest takes 40 characters
        taken.add(theirs)
        ids.append(theirs)
    if ids == [call["id"] for call in answer.tool_calls]:
        return answer
    renamed = [(call["id"], own) for call, own in zip(answer.tool_calls, ids, strict=True)]
    # Some answers name their calls once more, as their company wrote them, and that goes back to it too.
    blocks = answer.content
    if isinstance(blocks, list):
        blocks = _rename(_rename(blocks, "tool_use", "id", renamed), "function_call", "call_id", renamed)
    extra = dict(answer.additional_kwargs)
    if isinstance(raw := extra.get("tool_calls"), list):
        extra["tool_calls"] = _rename(raw, "function", "id", renamed)
    calls = [{**call, "id": own} for call, own in zip(answer.tool_calls, ids, strict=True)]
    return answer.model_copy(update={"content": blocks, "tool_calls": calls, "additional_kwargs": extra})


def _rename(blocks: list[Any], kind: str, key: str, renamed: list[tuple[str | None, str]]) -> list[Any]:
    """The blocks of this `kind`, each with its call's new id: the first "call_0" is the first call named so."""
    left = list(renamed)
    result: list[Any] = []
    for block in blocks:
        if isinstance(block, dict) and block.get("type") == kind:
            at = next((i for i, (theirs, _) in enumerate(left) if theirs == block.get(key)), None)
            if at is not None:
                block = {**block, key: left.pop(at)[1]}
        result.append(block)
    return result
