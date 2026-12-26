"""What a person changed in what a bot was about to do, in a few lines for the model that writes the lesson (ADR 0062).

A run that read text from outside gives `only_theirs`: the words the person put in and facts BotDesk counted itself.
What the bot had written may repeat an email or a page, and a lesson must never be worded by one (ADR 0045). Nor by the
names an MCP server, somebody's API or a local agent gives its tools and their fields: those are outside text too, and
so is the button a browser step is titled after. BotDesk has its own words for all of them."""

import json
import re
from collections.abc import Mapping
from difflib import SequenceMatcher
from typing import Any

from src.plugins.registry import RegisteredTool
from src.runtime.lessons import cut

# What a tool that BotDesk's plugins don't have did, by its risk class.
_KINDS = {
    "read": "Something looked up",
    "write-internal": "Something changed in BotDesk",
    "write-external": "Something changed in another app",
    "external-send": "Something sent out of BotDesk",
    "spend": "Something that costs money",
    "destructive": "Something deleted",
    "credential": "A change to who can reach what",
}
AROUND = 6  # words left and right of a change, so it can be understood
PASSAGE_CHARS = 400
MOST_PASSAGES = 6  # per field
MOST_FIELDS = 6
MOST_WORDS = 2000  # comparing longer texts takes too long: only how long they were is said
MOVED_WORDS = 5  # so many in a row that were there before: moved, not written
LENGTH_CHANGED = 1.5  # times as long, or as short


def kind_of(tool: RegisteredTool | None, risk: str) -> str:
    """What was done, in BotDesk's own words only."""
    return tool.spec.title if tool else _KINDS.get(risk, "Something it did")


def changed_lines(
    before: Mapping[str, Any], after: Mapping[str, Any], *, only_theirs: bool, named_by_us: bool = True
) -> list[str]:
    """One or more lines per field that differs, in the order the tool has them. `named_by_us`: the names of the
    fields are BotDesk's own words."""
    lines: list[str] = []
    names = [name for name in dict.fromkeys([*before, *after]) if _text(before.get(name)) != _text(after.get(name))]
    for name in names[:MOST_FIELDS]:
        old, new = _text(before.get(name)), _text(after.get(name))
        field = _field(name) if named_by_us or not only_theirs else "It"
        lines += _passages(field, old.split(), new.split(), only_theirs=only_theirs)
        lines += _length(field, len(old.split()), len(new.split()))
    return lines


def _passages(field: str, old: list[str], new: list[str], *, only_theirs: bool) -> list[str]:
    if max(len(old), len(new)) > MOST_WORDS:
        return [f"{field}: they rewrote it."]
    matcher = SequenceMatcher(None, old, new, autojunk=False)
    if only_theirs:
        return _their_words(field, matcher, old, new)
    lines = []
    for group in list(matcher.get_grouped_opcodes(AROUND))[:MOST_PASSAGES]:
        was, now = old[group[0][1] : group[-1][2]], new[group[0][3] : group[-1][4]]
        lines.append(f"{field}: {_quoted(was)} became {_quoted(now)}")
    return lines


def _their_words(field: str, matcher: SequenceMatcher[str], old: list[str], new: list[str]) -> list[str]:
    put_in = [
        words
        for tag, _, _, start, end in matcher.get_opcodes()
        if tag in ("insert", "replace") and (words := new[start:end]) and not _was_there(words, old)
    ]
    if not put_in:
        return [f"{field}: they took words out, or moved them, and wrote nothing new."]
    return [f"{field}: they wrote {_quoted(words)}" for words in put_in[:MOST_PASSAGES]]


def _was_there(words: list[str], old: list[str]) -> bool:
    """Whether they moved it from somewhere else in the text: all of it, or a few words in a row."""
    several = min(len(words), MOVED_WORDS)
    return several > 1 and bool(_runs_of(words, several) & _runs_of(old, several))


def _runs_of(words: list[str], length: int) -> set[tuple[str, ...]]:
    """Every so many words in a row, without case and punctuation."""
    plain = [re.sub(r"\W", "", word).lower() for word in words]
    return {tuple(plain[at : at + length]) for at in range(len(plain) - length + 1)}


def _length(field: str, old: int, new: int) -> list[str]:
    if abs(old - new) < 20 or max(old, new) < LENGTH_CHANGED * min(old, new):
        return []
    return [f"{field}: it went from {old} words to {new}."]


def _quoted(words: list[str]) -> str:
    return f'"{cut(" ".join(words), PASSAGE_CHARS)}"' if words else "nothing"


def _field(name: str) -> str:
    """`reply_to` or `replyTo` as people read it: "Reply to"."""
    spaced = re.sub(r"(?<=[a-z])(?=[A-Z])|[_\-.]+", " ", name).strip().lower()
    return cut(spaced, 40).capitalize() or "It"


def _text(value: Any) -> str:
    if value is None:
        return ""
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
