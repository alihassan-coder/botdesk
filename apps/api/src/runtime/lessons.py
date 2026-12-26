"""Lessons (ADR 0062) as plain text: how one is written down, when two say the same, and how much room there is.
No database and no model here."""

import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass

from botdesk_plugin_sdk import show_hidden

from src.models.lesson import LESSON_CHARS

# A bot reads its lessons at the start of every task, so there's room for few: everyone's and one person's together.
MOST_LESSONS = 20
MOST_LESSON_CHARS = 2000

_WORD = re.compile(r"[^\W_]+(?:['\u2019][^\W_]+)?")
_NUMBER = re.compile(r"\d+(?:[.,:]\d+)*")
# Words that say too little to compare by.
_SMALL = frozenset({"a", "an", "and", "are", "at", "be", "for", "in", "is", "it", "its", "of", "on", "or", "please"})
_SMALL |= {"that", "the", "this", "to", "when", "with", "you", "your"}
_TURNS_AROUND = frozenset({"avoid", "can't", "cannot", "doesn't", "don't", "dont", "isn't", "never", "no", "none"})
_TURNS_AROUND |= {"not", "stop", "without", "won't"}
_ALIKE = 0.6  # of all the words in either, how many are in both


def tidy(text: str) -> str:
    """One line, nothing hidden in it, and an end: what a person reads is what the bot gets."""
    return show_hidden(" ".join(text.split()))[:LESSON_CHARS].rstrip()


def cut(text: str, limit: int) -> str:
    """On one line, at most so long."""
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "\u2026"


def alike(one: str, other: str) -> bool:
    """Whether two lessons say about the same, as far as their words show. Another number, or a "not" in only
    one of them, makes them different ones."""
    if _NUMBER.findall(one) != _NUMBER.findall(other):
        return False
    first, second = _words(one), _words(other)
    if bool(first & _TURNS_AROUND) != bool(second & _TURNS_AROUND):
        return False
    first, second = first - _SMALL, second - _SMALL
    both = first | second
    return bool(both) and len(first & second) / len(both) >= _ALIKE


def like_any(text: str, others: Collection[str]) -> bool:
    return any(alike(text, other) for other in others)


def _words(text: str) -> set[str]:
    return {word.replace("\u2019", "'") for word in _WORD.findall(text.lower())}


@dataclass(frozen=True)
class Taught:
    """The lessons a run works by: everyone's, and those of the person whose chat it is."""

    everyone: Sequence[str] = ()
    own: Sequence[str] = ()


NOTHING_TAUGHT = Taught()


@dataclass(frozen=True)
class Room:
    """How much of a bot's room for lessons is taken, where it's taken most (one person's chats)."""

    lessons: int = 0
    characters: int = 0

    def fits(self, texts: Sequence[str]) -> bool:
        return (
            self.lessons + len(texts) <= MOST_LESSONS
            and self.characters + sum(len(text) for text in texts) <= MOST_LESSON_CHARS
        )
