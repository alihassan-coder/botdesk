"""Lessons (ADR 0062) as plain text: how one is written down, when two say the same, and how much room there is.
No database and no model here."""

import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass

from botdesk_plugin_sdk import show_hidden

_NUMBER = re.compile(r"\d+(?:[.,:]\d+)*")
_AROUND_WORDS = ".,;:!?()[]{}\"'\u201c\u201d\u201e\u201a\u2018\u2019\u00ab\u00bb\u2026"
# Words a sentence means the same without. Short ones that matter ("to", "from", "before", "only") aren't here.
_SMALL = frozenset({"a", "an", "the", "please", "always"})
_NOT = "not"
_TURNS_AROUND = frozenset({"can't", "cannot", "don't", "dont", "never", "no", _NOT, "won't"})
_ALIKE = 0.6  # of all the words in either, how many are in both

# Where a sentence ends: a sign and a space, or one of the signs that need no space after them.
_END = re.compile(r"(?:[.!?][\"')\]\u201d\u2019]*(?=\s)|[\u3002\uff01\uff1f\u061f\u06d4])\s*")
_SHORTENED = frozenset({"a.m", "approx", "bzw", "ca", "co", "corp", "dr", "e.g", "etc", "i.e", "inc", "jr", "ltd"})
_SHORTENED |= {"mr", "mrs", "ms", "no", "nr", "p.m", "prof", "sr", "st", "u.k", "u.s", "vs", "z.b"}


def tidy(text: str) -> str:
    """One line with nothing hidden in it: what a person reads is what the bot gets. Never shortened: half a
    sentence says something else. Whoever keeps it checks that it isn't longer than `LESSON_CHARS`."""
    return show_hidden(" ".join(text.split()))


def one_sentence(text: str) -> str:
    """The first sentence of what a model wrote, whole. What it adds after that, a person didn't ask for."""
    paragraph = " ".join(re.split(r"\n\s*\n", text.strip())[0].split())
    for end in _END.finditer(paragraph):
        last_word = paragraph[: end.start()].rpartition(" ")[2].strip(_AROUND_WORDS).lower()
        shortened = end[0].startswith(".") and (last_word in _SHORTENED or len(last_word) == 1)
        goes_on = paragraph[end.end() :].lstrip(_AROUND_WORDS)[:1].islower()
        if not shortened and not goes_on:
            return paragraph[: end.end()].rstrip()
    return paragraph


def cut(text: str, limit: int) -> str:
    """On one line, at most so long."""
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "\u2026"


def same_words(one: str, other: str) -> bool:
    """Whether two lessons are the same sentence, but for a "please" or "don't" for "never"."""
    return bool(words := _words(one)) and words == _words(other)


def alike(one: str, other: str) -> bool:
    """Whether one of two lessons says what the other does, and at most a little more. Another word in each
    ("English", "German"), another number, or a "not" in only one of them makes them different ones."""
    if _NUMBER.findall(one) != _NUMBER.findall(other):
        return False
    first, second = set(_words(one)), set(_words(other))
    if (_NOT in first) != (_NOT in second) or (first - second and second - first):
        return False
    both = first | second
    return bool(both) and len(first & second) / len(both) >= _ALIKE


def like_any(text: str, others: Collection[str]) -> bool:
    return any(alike(text, other) for other in others)


def _words(text: str) -> list[str]:
    """What it says, word by word: "10%" and "$50" stay whole, and every way to say no is the same."""
    words = [word.strip(_AROUND_WORDS).replace("\u2019", "'") for word in text.lower().split()]
    return [_NOT if word in _TURNS_AROUND else word for word in words if word and word not in _SMALL]


@dataclass(frozen=True)
class Taught:
    """The lessons a run works by: everyone's, and those of the person whose chat it is."""

    everyone: Sequence[str] = ()
    own: Sequence[str] = ()


NOTHING_TAUGHT = Taught()


@dataclass(frozen=True)
class Room:
    """How many lessons a bot can hold. It reads them at the start of every task, so there's room for few."""

    most_lessons: int
    most_characters: int

    def holds(self, texts: Sequence[str]) -> bool:
        return len(texts) <= self.most_lessons and sum(map(len, texts)) <= self.most_characters


# Two rooms, so that nobody's own lessons keep the team from teaching the bot something, and the other way round.
ROOM_FOR_EVERYONE = Room(12, 1200)
ROOM_FOR_ONE = Room(8, 800)
