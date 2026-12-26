"""What a person changed in what a bot was about to do, in a few lines for the model that writes the lesson (ADR 0062).

A run that read text from outside gives `only_theirs`: the words the person put in (`own_words`) and facts BotDesk
counted itself. When they say too little to make a sentence of, that's nothing, and nobody is asked. What the bot had
written may repeat an email or a page, and a lesson must never be worded by one (ADR 0045). Nor by the names an MCP
server, somebody's API or a local agent gives its tools and their fields: those are outside text too, and so is the
button a browser step is titled after. BotDesk has its own words for all of them."""

import json
import re
from collections.abc import Mapping
from difflib import SequenceMatcher
from typing import Any

from src.plugins.registry import RegisteredTool
from src.runtime.lessons import cut
from src.runtime.own_words import Before, texts_in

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
MOST_CHARACTERS = 200_000  # the same, for finding what of all of it is theirs
LENGTH_CHANGED = 1.5  # times as long, or as short


def kind_of(tool: RegisteredTool | None, risk: str) -> str:
    """What was done, in BotDesk's own words only."""
    return tool.spec.title if tool else _KINDS.get(risk, "Something it did")


def changed_lines(
    before: Mapping[str, Any], after: Mapping[str, Any], *, only_theirs: bool, named_by_us: bool = True
) -> list[str]:
    """One or more lines per field that differs, in the order the tool has them. `named_by_us`: the names of the
    fields are BotDesk's own words."""
    names = [name for name in dict.fromkeys([*before, *after]) if _text(before.get(name)) != _text(after.get(name))]
    called = {name: _field(name) if named_by_us or not only_theirs else "It" for name in names[:MOST_FIELDS]}
    theirs = _their_words(before, after, called) if only_theirs else {}
    lines: list[str] = []
    for name, field in called.items():
        old, new = _text(before.get(name)).split(), _text(after.get(name)).split()
        lines += theirs.get(name, []) if only_theirs else _passages(field, old, new)
        lines += _length(field, len(old), len(new))
    return lines


def _passages(field: str, old: list[str], new: list[str]) -> list[str]:
    if max(len(old), len(new)) > MOST_WORDS:
        return [f"{field}: they rewrote it."]
    matcher = SequenceMatcher(None, old, new, autojunk=False)
    lines = []
    for group in list(matcher.get_grouped_opcodes(AROUND))[:MOST_PASSAGES]:
        was, now = old[group[0][1] : group[-1][2]], new[group[0][3] : group[-1][4]]
        lines.append(f"{field}: {_quoted(was)} became {_quoted(now)}")
    return lines


def _their_words(
    before: Mapping[str, Any], after: Mapping[str, Any], called: Mapping[str, str]
) -> dict[str, list[str]]:
    """What they wrote in each field, or nothing in any when all of it together says too little."""
    if len(_text(before)) + len(_text(after)) > MOST_CHARACTERS:
        return {}
    had = Before.of(before)
    wrote = {name: [each for text in texts_in(after.get(name)) for each in had.new_in(text)] for name in called}
    if not any(passage.says_enough for passages in wrote.values() for passage in passages):
        return {}
    return {
        name: [f'{called[name]}: they wrote "{passage.text}"' for passage in passages[:MOST_PASSAGES]]
        for name, passages in wrote.items()
    }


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
