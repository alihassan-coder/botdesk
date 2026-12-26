"""What a person wrote themselves, when they changed what a bot was about to do (ADR 0062).

After a run read text from outside, what the bot had written may repeat it, and a lesson may hear only the person.
Where a field differs isn't what they wrote: a sentence moved from the body to the subject differs there too, and one
new digit changes all of a Chinese sentence, which is one word to `split()`. So the new text is held against everything
the action had before. What was there, in any field and in any order, is left out, and "\u2026" stands for it."""

import math
import re
import unicodedata
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Any, Literal

from src.runtime.lessons import PIECE, TURNS_AROUND, cut, has_no_spaces, pieces, weight

GAP = "\u2026"
FAR = 6  # so many old words between two of their own: these are two passages
PASSAGE_CHARS = 400
MOST_OF_A_WORD = 2 / 3  # so much of it was there: it's an old word in another form ("invoice", "invoices")
LONG_WORD = 40  # letters; longer ones are compared piece by piece
SHORT_NUMBER = 7  # digits; a longer one may be an account or a phone
SMALL_WORD = 3  # letters: "to", "for", "at"
WORDS_FOR_A_SENTENCE = 3  # in a row
WEIGHT_FOR_A_SENTENCE = 6  # the same in text without spaces: three Chinese characters

_EDGES = re.compile(r"^[^\w%$\u20ac\u00a3\u00a5]+|[^\w%$\u20ac\u00a3\u00a5]+$")
_PART = re.compile(r"[^\W_]+")  # of "from-now-on"
_NUMBER = re.compile(r"\d+(?:[.,:]\d+)*%?")


@dataclass(frozen=True)
class Passage:
    text: str
    says_enough: bool  # for a sentence to be made of it


@dataclass(frozen=True)
class _Word:
    shown: str  # what of it is theirs, with a gap where something was there before
    whose: Literal["theirs", "partly theirs", "ties", "old"]


_OLD = _Word(GAP, "old")


@dataclass(frozen=True)
class Before:
    """All the text an action had, ready to look things up in."""

    words: frozenset[str]
    pairs: frozenset[tuple[str, str]]  # two words next to each other
    starts: frozenset[str]  # how its words start
    pieces: frozenset[str]

    @classmethod
    def of(cls, action: Mapping[str, Any]) -> "Before":
        texts = [_lower(_clean(text)).split() for value in action.values() for text in texts_in(value, names=True)]
        plain = [[_plain(word) for word in text] for text in texts]
        raw = {word for text in texts for word in text}
        letters = {part for word in raw for part in _letters_in(word)}
        return cls(
            words=frozenset(word for text in plain for word in text if word),
            pairs=frozenset(pair for text in plain for pair in pairwise(text)),
            starts=frozenset(part[:end] for part in letters for end in range(1, min(len(part), LONG_WORD) + 1)),
            pieces=frozenset(word[start:end] for word in raw for start, end in _stretches(word)),
        )

    def new_in(self, text: str) -> list[Passage]:
        """What of this text wasn't there before."""
        written = _clean(text).split()
        plain = [_plain(word) for word in written]
        words = [
            _Word(word, "ties") if self._ties_together(word, plain, at) else self._own_part(word, plain[at])
            for at, word in enumerate(written)
        ]
        return [passage for part in _apart(words) if (passage := _passage(part)) is not None]

    def _ties_together(self, word: str, plain: Sequence[str], at: int) -> bool:
        """A small word, or a "never", that was somewhere before, but not next to what it stands next to now. By
        itself it says nothing of what was there; without it, their own words would say something else."""
        mine = plain[at]
        is_small = len(mine) <= SMALL_WORD and mine.isalpha() and _EDGES.sub("", word).islower()
        if mine not in self.words or not (is_small or mine in TURNS_AROUND):
            return False
        return not self.pairs.intersection(pairwise(plain[max(at - 1, 0) : at + 2]))

    def _own_part(self, word: str, plain: str) -> _Word:
        if not plain or plain in self.words:
            return _OLD
        if _is_letters(plain) and len(plain) <= LONG_WORD and not has_no_spaces(plain):
            return _OLD if self._was_nearly_there(plain) else _Word(word, "theirs")
        lower, theirs = _lower(word), [True] * len(word)
        for start, end in _stretches(lower):
            if lower[start:end] in self.pieces:
                theirs[start:end] = [False] * (end - start)
        for part in _PART.finditer(lower):
            if part[0] in self.words:
                theirs[slice(*part.span())] = [False] * len(part[0])
        for number in _NUMBER.finditer(word):  # "10" of "10,000" would be another limit
            if any(theirs[slice(*number.span())]) and sum(map(str.isdigit, number[0])) <= SHORT_NUMBER:
                theirs[slice(*number.span())] = [True] * len(number[0])
        if all(theirs):
            return _Word(word, "theirs")
        shown = _with_gaps(word, theirs)
        return _OLD if shown == GAP else _Word(shown, "partly theirs")

    def _was_nearly_there(self, plain: str) -> bool:
        """Another form of an old word: it starts the same, for the most part."""
        start = plain[: math.ceil(len(plain) * MOST_OF_A_WORD)]
        while weight(start) < PIECE and len(start) < len(plain):
            start = plain[: len(start) + 1]
        return weight(start) >= PIECE and start in self.starts


def texts_in(value: Any, *, names: bool = False) -> Iterator[str]:
    """Every text and number in it, however deep. `names`: those of its fields too."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for name, inner in value.items():
            if names:
                yield str(name)
            yield from texts_in(inner, names=names)
    elif isinstance(value, list | tuple):
        for inner in value:
            yield from texts_in(inner, names=names)
    elif isinstance(value, int | float) and not isinstance(value, bool):
        yield str(value)


def _clean(text: str) -> str:
    """One way to write each character, and none that can't be seen, so that what looks the same is the same."""
    plain = unicodedata.normalize("NFKC", text)
    return "".join(character for character in plain if unicodedata.category(character) != "Cf")


def _plain(word: str) -> str:
    return _EDGES.sub("", _lower(word)).replace("\u2019", "'")


def _lower(text: str) -> str:
    """As long as before, so that a place in one is the same place in the other: a Turkish \u0130 would become two."""
    return "".join(small if len(small := character.lower()) == 1 else character for character in text)


def _is_letters(word: str) -> bool:
    return all(character == "'" or unicodedata.category(character)[0] in "LM" for character in word)


def _stretches(word: str) -> Iterator[tuple[int, int]]:
    """Its pieces, and those with a character or two more: so of a sentence in which one digit changed, what stands
    right before the digit is found too."""
    for start, end in pieces(word):
        for longer in range(end, min(start + PIECE, len(word)) + 1):
            yield start, longer


def _letters_in(word: str) -> list[str]:
    """The words in it, in scripts that put spaces between them: "billing", "evil" and "example" of an address."""
    if _is_letters(word) and not has_no_spaces(word):
        return [word]
    return "".join(
        character if _is_letters(character) and not has_no_spaces(character) else " " for character in word
    ).split()


def _with_gaps(word: str, theirs: Sequence[bool]) -> str:
    """Only the characters that are theirs. A sign without a letter or a digit isn't worth showing."""
    shown = "".join(character if own else "\0" for character, own in zip(word, theirs, strict=True))
    parts = [part if any(map(str.isalnum, part)) else "" for part in re.split("\0+", shown)]
    return re.sub(f"{GAP}+", GAP, GAP.join(parts))


def _apart(words: Sequence[_Word]) -> Iterator[list[_Word]]:
    part: list[_Word] = []
    gone = 0
    for word in words:
        gone = gone + 1 if word is _OLD else 0
        part.append(word)
        if gone == FAR:
            yield part
            part = []
    yield part


def _passage(words: Sequence[_Word]) -> Passage | None:
    if not any(word.whose in ("theirs", "partly theirs") for word in words):
        return None
    shown = re.sub(rf"{GAP}(?: {GAP})+", GAP, " ".join(word.shown for word in words)).strip(f"{GAP} ")
    in_a_row = "".join({"theirs": "x", "ties": "-"}.get(word.whose, " ") for word in words).split()
    enough = any(len(run) >= WORDS_FOR_A_SENTENCE and run.count("x") > 1 for run in in_a_row) or any(
        has_no_spaces(part) and weight(part) >= WEIGHT_FOR_A_SENTENCE for part in re.split(f"[{GAP} ]", shown)
    )
    return Passage(cut(shown, PASSAGE_CHARS), says_enough=enough)
