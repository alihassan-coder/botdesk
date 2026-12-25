"""`read_result`: the rest of a long tool result.

A model gets the start and the end of an answer that's longer than it reads well (`tool_pipeline.RESULT_CHARS`),
and later in a long run only the start (`compaction.py`). The whole answer is saved with the call, so the bot
reads on from there, or looks for words in it, without making the call again: that may cost money, answer
something else by now, or not be able to give less at a time. Answered like `read_skill`: it changes nothing
and reads only what this run was already given, so no approval and no record of its own."""

import json
import re
import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from src.runtime import tool_pipeline
from src.services import tool_execution_service
from src.services.text_parts import part_of

READ_RESULT = "read_result"
_AROUND = 300  # characters shown on each side of words that were found
_PLACES = 12
_FIND_CHARS = 200  # looking for more words than that holds everybody up in a long result
_ROOM = tool_pipeline.RESULT_CHARS - 500  # for the pieces found, as the model gets them

READ_RESULT_SPEC: dict[str, object] = {
    "type": "function",
    "function": {
        "name": READ_RESULT,
        "description": (
            "Read more of a long tool result that was cut, without calling that tool again: a part of it from "
            "start, or the places where some words are."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "result": {"type": "string", "description": "The result's id, from the note where it was cut."},
                "start": {"type": "integer", "description": "The character to read from. 0 is its beginning."},
                "find": {"type": "string", "description": "Words to look for in the whole result, instead of start."},
            },
            "required": ["result"],
        },
    },
}


async def read(
    db: AsyncSession, run_id: uuid.UUID, tools: tool_pipeline.ToolLookup, args: dict[str, Any]
) -> tuple[str, bool]:
    """What the bot is answered, and whether that's a failure."""
    call_id = str(args.get("result") or "").strip()
    recorded = await tool_execution_service.find(db, run_id, call_id) if call_id else None
    call = recorded.execution if recorded else None
    if call is None or call.status != "succeeded" or call.result is None:
        return "There's no such result in this task. The id is in the note where a result was cut.", True
    whole = tool_pipeline.as_text(call.result)
    words = str(args.get("find") or "").strip()
    about, text = _places(whole, words) if words else _part(whole, _number(args.get("start")))
    if not text:
        return about, True
    tool = tools.get(call.tool_name)
    # A tool that's gone can't say whether its answers come from outside: then they do.
    untrusted = tool is None or tool.spec.untrusted_output
    return f"{about}\n{tool_pipeline.shown(call.tool_name, text, untrusted=untrusted)}", False


def _part(whole: str, start: int) -> tuple[str, str]:
    if start >= len(whole):
        return f"The result has {len(whole):,} characters, so there's nothing from {start:,} on.", ""
    text, next_start = part_of(whole, start, as_read=tool_pipeline.as_outside_text)
    more = f"Read on with start {next_start}." if next_start is not None else "That's its end."
    return f"Characters {start:,} to {start + len(text):,} of {len(whole):,}. {more}", text


def _places(whole: str, words: str) -> tuple[str, str]:
    if len(words) > _FIND_CHARS:
        return f"Look for at most {_FIND_CHARS} characters.", ""
    # As it stands in the saved text, where a quote or a line break is written as in JSON.
    pattern = re.escape(json.dumps(words, ensure_ascii=False)[1:-1])
    shown: list[str] = []
    count = shown_to = 0
    room = _ROOM
    for found in re.finditer(pattern, whole, re.IGNORECASE):
        count += 1
        if found.start() < shown_to or room <= 0:
            continue  # it's in the piece before it, or there are enough
        start, end = max(found.start() - _AROUND, 0), found.end() + _AROUND
        piece = f"[from {start}] {whole[start:end]}"
        room -= len(tool_pipeline.as_outside_text(piece)) + 2
        if room < 0 or len(shown) == _PLACES:
            room = 0
            continue
        shown.append(piece)
        shown_to = end
    if not count:
        return f'"{words[:100]}" isn\'t in the result ({len(whole):,} characters). Try other words, or read it.', ""
    places = "1 place" if count == 1 else f"{count:,} places"
    some = f" The first {len(shown)} pieces:" if room <= 0 else ""
    return f"Found in {places} of a result of {len(whole):,} characters.{some}", "\n\n".join(shown)


def _number(value: Any) -> int:
    try:
        return max(int(value or 0), 0)
    except (TypeError, ValueError, OverflowError):
        return 0
