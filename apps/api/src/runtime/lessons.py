"""Lessons (ADR 0062) as plain text: how one is written down, when two say the same or speak of the same thing, and
how much room there is. No database and no model here."""

import re
from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass

from botdesk_plugin_sdk import show_hidden

_NUMBER = re.compile(r"\d+(?:[.,:]\d+)*")
_AROUND_WORDS = ".,;:!?()[]{}\"'\u201c\u201d\u201e\u201a\u2018\u2019\u00ab\u00bb\u2026"
# Words a sentence means the same without. Short ones that matter ("to", "from", "before", "only") aren't here.
_SMALL = frozenset({"a", "an", "the", "please", "always"})
_NOT = "not"
TURNS_AROUND = frozenset({"can't", "cannot", "don't", "dont", "never", "no", _NOT, "won't"})
_ALIKE = 0.6  # of all the words in either, how many are in both

# Words that say little about what a lesson is about, besides those of up to three letters.
_LINKS = frozenset({"above", "after", "before", "below", "each", "every", "from", "into", "least", "less", "more"})
_LINKS |= {"most", "only", "over", "than", "that", "their", "them", "they", "this", "under", "when", "with", "your"}
_SAME_THING = 0.6  # of what two lessons are about, how much is in both; a number counts twice, being the limit itself
_PERCENT = re.compile(r"(?<=\d)\s*(?:%|per ?cent\b|prozent\b)", re.IGNORECASE)

# A full stop after so short a word may belong to it ("excl. VAT"), and after these longer ones too.
_MAY_BE_SHORTENED = 4
_SHORTENED = frozenset({"addnl", "addtl", "approx", "aprox", "assoc", "ausschl", "avail", "einschl", "equiv"})
_SHORTENED |= {"insbes", "maint", "messrs", "zuz\u00fcgl"}
_WORDS_IN_A_SENTENCE = 3

# Scripts that put no spaces between words: Thai, Lao, Burmese, Khmer, Japanese, Chinese.
_NO_SPACES = re.compile(r"[\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff]")
_HEAVY = re.compile(r"[\u3400-\u9fff\uac00-\ud7af\uf900-\ufaff]")  # one character says about what two letters do
PIECE = 4  # letters, or two Chinese or Korean characters


def tidy(text: str) -> str:
    """One line with nothing hidden in it: what a person reads is what the bot gets. Never shortened: half a
    sentence says something else. Whoever keeps it checks that it isn't longer than `LESSON_CHARS`."""
    return show_hidden(" ".join(text.split()))


def one_sentence(text: str) -> str:
    """The first sentence of what a model wrote: what it adds after that, a person didn't ask for. All of it where it
    isn't sure that a sentence ends. Too much can be read and shortened; half a sentence says something else."""
    for end in re.finditer(r"[.!?](?=(\s+)(\S))", text):
        first = text[: end.end()].split()
        new_paragraph = re.search(r"\n\s*\n", end[1]) is not None
        if len(first) >= _WORDS_IN_A_SENTENCE and (new_paragraph or (end[2].isupper() and _surely_ends(first[-1]))):
            return " ".join(first)
    return " ".join(text.split())


def _surely_ends(last: str) -> bool:
    """Whether this word and its sign end a sentence before a capital letter. Not when the sign may be the word's own:
    "excl. VAT", "3. Oktober", "Yahoo! Mail", or stands in a quotation."""
    word, sign = last[:-1], last[-1]
    if word.endswith("%"):
        return True
    if not word.isalpha() or not word[0].islower():
        return False
    return sign != "." or (len(word) > _MAY_BE_SHORTENED and word not in _SHORTENED)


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


def rival_of(text: str, others: Sequence[str]) -> int | None:
    """Which of the others speaks of the same thing as this lesson, so that a bot can't work by both, or needn't: it
    says the opposite, sets another limit, or says the same in other words. Which of those, a person sees at once."""
    shared = [_shared(text, other) for other in others]
    closest = max(range(len(others)), key=shared.__getitem__, default=None)
    return closest if closest is not None and shared[closest] > _SAME_THING else None


def _shared(one: str, other: str) -> float:
    """How much of what two lessons are about is in both, from 0 to 1."""
    first, second = _content(one), _content(other)
    in_both = _found_in(first, second) + _found_in(second, first)
    words, others = _words(one), _words(other)
    if in_both and len(words) == len(others) and sum(a != b for a, b in zip(words, others, strict=True)) == 1:
        return 1.0  # "Answer in English.", "Answer in German."
    return in_both / max(_total(first) + _total(second), 1)


def _content(text: str) -> list[str]:
    """The words that say what it's about. Of a number only what it counts: "10%" and "15%" are one limit for the
    same thing, "9:00" is another thing."""
    content: list[str] = []
    for word in _words(_PERCENT.sub("%", text)):
        if has_no_spaces(word):
            content += [word[start:end] for start, end in pieces(word)]
        elif any(map(str.isdigit, word)) and not any(map(str.isalpha, word)):
            content.append(re.sub(r"\d+(?:[.,]\d+)*", "#", word))
        elif len(word) > 3 and word not in _LINKS:
            content.append(word)
    return content


def _found_in(content: Sequence[str], other: Sequence[str]) -> int:
    return _total([word for word in content if any(_same_word(word, each) for each in other)])


def _total(content: Sequence[str]) -> int:
    return sum(2 if "#" in word else 1 for word in content)


def _same_word(one: str, other: str) -> bool:
    """Also in another form: "discount" and "discounts", "write" and "writing"."""
    start = next((at for at, (a, b) in enumerate(zip(one, other, strict=False)) if a != b), min(len(one), len(other)))
    return one == other or (start >= PIECE and max(len(one), len(other)) - start <= 3)


def _words(text: str) -> list[str]:
    """What it says, word by word: "10%" and "$50" stay whole, and every way to say no is the same."""
    words = [word.strip(_AROUND_WORDS).replace("\u2019", "'") for word in text.lower().split()]
    return [_NOT if word in TURNS_AROUND else word for word in words if word and word not in _SMALL]


def has_no_spaces(text: str) -> bool:
    """Whether it holds a script that doesn't put spaces between words, so `split()` doesn't find them."""
    return _NO_SPACES.search(text) is not None


def pieces(word: str) -> Iterator[tuple[int, int]]:
    """Where each few characters in a row start and end: long enough that it's no accident to find them twice."""
    for start in range(len(word)):
        for end in range(start + 1, min(start + PIECE, len(word)) + 1):
            if weight(word[start:end]) >= PIECE:
                yield start, end
                break


def weight(text: str) -> int:
    """How much it says, counted in letters."""
    return len(text) + len(_HEAVY.findall(text))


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
