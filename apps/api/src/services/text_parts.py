"""One part of a long text, small enough that the model reads all of it.

The tool pipeline cuts the middle out of an answer longer than `RESULT_CHARS`. A tool that gives a long text
in parts has to stay under that, or the bot goes on at `next_start` and never learns that it missed anything."""

import json
from collections.abc import Callable

READ_CHARS = 9_000
# As the model gets it: JSON, with every "<" escaped. Room is left for the rest of the answer (a path or an
# address, a title, a note).
_ENCODED_CHARS = 10_500


def _in_an_answer(part: str) -> str:
    return json.dumps(part, ensure_ascii=False).replace("<", "\\u003c")


def part_of(text: str, start: int, *, as_read: Callable[[str], str] = _in_an_answer) -> tuple[str, int | None]:
    """The text from `start` that fits one answer, ending between words (an address is never cut in two), and
    where the next part begins (None: that was all). The parts put together are the text, character by character.
    `as_read`: a part as the model gets it, which may be longer."""
    size = READ_CHARS
    while True:
        end = start + size
        if end < len(text):
            space = max(text.rfind("\n", start, end), text.rfind(" ", start, end))
            end = space if space > start + size // 2 else end
        part = text[start:end]
        if len(as_read(part)) <= _ENCODED_CHARS or size <= 1_000:
            return part, end if end < len(text) else None
        size = size * 3 // 4  # a text full of quotes and brackets takes more room than its characters
