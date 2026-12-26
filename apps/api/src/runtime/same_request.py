"""Whether two messages of one person ask for the same thing (ADR 0065), as plain text: the same words, give or take a
slip of the finger, "please", a greeting, and which part of the sentence comes first. No database and no model here.

Another number, name, date, address or link makes it another request: the order number of last week must not come back
every Monday. When in doubt it's another one. What this can't know: two names in small letters that are a slip apart
("marina", "martina"). The person reads the exact words before anything comes of it."""

import re
import unicodedata
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from itertools import pairwise

from src.runtime.lessons import PIECE, has_no_spaces, weight

LEAST_WORDS = 4
MOST_CHARACTERS = 400
_MOSTLY = 0.75  # of a request's words, so many in another text: that speaks of the same thing

_AROUND_WORDS = ".,;:!?()[]{}\"'\u201c\u201d\u201e\u201a\u2018\u2019\u00ab\u00bb\u2026\u060c\u061b\u061f\u06d4"
_AROUND_WORDS += "\u3001\u3002\uff01\uff1f\uff0c*_~`"
_ENDS_A_SENTENCE = re.compile(r"[.!?:\u061f\u06d4]\W*$")
# Written on an Arabic keyboard, Urdu has other letters that look the same.
_ONE_LETTER = str.maketrans({"\u0643": "\u06a9", "\u064a": "\u06cc", "\u0649": "\u06cc", "\u0647": "\u06c1"})
_ONE_LETTER |= str.maketrans({"\u2019": "'", "\u2018": "'", "\u2013": " ", "\u2014": " "})

# Words that ask nicely, wherever they stand.
_NICE = frozenset(
    {"please", "pls", "plz", "kindly", "again", "bitte", "nochmal", "nochmals", "\u067e\u0644\u06cc\u0632"}
)
_ARTICLES = frozenset({"a", "an", "the", "der", "die", "das", "den"})
_AT_THE_START = tuple(
    tuple(phrase.split())
    for phrase in [
        "please",
        "bitte",
        "hi",
        "hey",
        "hello",
        "ok",
        "okay",
        "good morning",
        "good afternoon",
        "good evening",
        "can you",
        "could you",
        "would you",
        "will you",
        "hallo",
        "guten morgen",
        "guten tag",
        "kannst du",
        "könntest du",
        "können sie",
        "hola",
        "buenos días",
        "por favor",
        "bonjour",
        "salut",
        "salam",
        "assalam o alaikum",
        "assalamualaikum",
        "سلام",
        "السلام علیکم",
        "براہ مہربانی",
        "براہ کرم",
    ]
)
_AT_THE_END = tuple(
    tuple(phrase.split())
    for phrase in [
        "please",
        "bitte",
        "again",
        "thanks",
        "thx",
        "thank you",
        "many thanks",
        "danke",
        "vielen dank",
        "gracias",
        "por favor",
        "merci",
        "shukriya",
        "شکریہ",
    ]
)

# Two words that a slip of the finger makes of each other, both of which people mean.
_TWO_WORDS = ({"contact", "contract"}, {"country", "county"})
_KEYS = ("qwertyuiop", "asdfghjkl", "zxcvbnm")
_BESIDE = {pair for row in _KEYS for a, b in pairwise(row) for pair in (a + b, b + a)}

# A date that passes: a routine would go on naming it.
_MONTHS = (
    "january|february|april|june|july|august|september|october|november|december|januar|februar|m\u00e4rz|juni|juli|"
    "oktober|dezember|enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre|"
    "janvier|f\u00e9vrier|avril|juin|juillet|ao\u00fbt|septembre|octobre|novembre|d\u00e9cembre|"
    "\u062c\u0646\u0648\u0631\u06cc|\u0641\u0631\u0648\u0631\u06cc|\u0645\u0627\u0631\u0686|"
    "\u0627\u067e\u0631\u06cc\u0644|\u062c\u0648\u0646|\u062c\u0648\u0644\u0627\u0626\u06cc|\u0627\u06af\u0633\u062a|"
    "\u0633\u062a\u0645\u0628\u0631|\u0627\u06a9\u062a\u0648\u0628\u0631|\u0646\u0648\u0645\u0628\u0631|"
    "\u062f\u0633\u0645\u0628\u0631"
)
# These mean something else too, unless a number stands beside them.
_PERHAPS_MONTHS = "may|march|mai|mars|jan|feb|mar|apr|jun|jul|aug|sept?|oct|okt|nov|dec|dez"
_NAMES_A_DATE = re.compile(
    rf"""\b\d{{4}}-\d\d?-\d\d?\b | \b\d\d?([./-])\d\d?\1\d{{2,4}}\b | \b\d\d?\.\d\d?\.(?!\d) | \b(?!24/7\b)\d\d?/\d\d?\b
    | \b\d\d?(?:st|nd|rd|th)\b | \b(?:{_MONTHS})\b
    | \b\d\d?\.?\s(?:of\s)?(?:{_PERHAPS_MONTHS})\b | \b(?:{_PERHAPS_MONTHS})\.?\s\d\d?\b""",
    re.VERBOSE,
)
# What it asks for stands somewhere else in the chat.
_POINTS_BACK = re.compile(
    r"\b(?:the same|same as|(?:as|like) (?:before|always|usual|yesterday|last (?:time|week|month))|dasselbe|"
    r"das gleiche|wie (?:immer|gestern|vorher|letzte[sn]? (?:mal|woche))|lo mismo|como siempre|comme d'habitude)\b"
)


@dataclass(frozen=True)
class _Word:
    text: str
    # A number, an address or a name: it's the same letter for letter, or it's another one.
    exact: bool


def same_request(one: str, other: str, *, called: Collection[str] = ()) -> bool:
    """`called`: what the bot goes by, which says nothing about the request."""
    first, second = _words(one, called), _words(other, called)
    if not first or len(first) != len(second):
        return False
    return all(map(_same_word, first, second)) or _one_part_moved(first, second)


def stands_alone(text: str, *, called: Collection[str] = ()) -> bool:
    """Whether a routine could work from these words, next week too: all it asks for is in them, and they name no date
    that passes. A command (/research) isn't words a routine reads."""
    if len(text) > MOST_CHARACTERS or text.lstrip().startswith("/"):
        return False
    plain = _plain(text).lower()
    if _NAMES_A_DATE.search(plain) or _POINTS_BACK.search(plain):
        return False
    return sum(_counts_for(_bare(raw)) for raw in _said(text, called)) >= LEAST_WORDS


def short_name(request: str, *, called: Collection[str] = (), limit: int = 60) -> str:
    """What to call it: its first words, without the nice ones."""
    said = " ".join(_said(request, called)).strip(_AROUND_WORDS)
    if len(said) > limit:
        said = said[:limit].rsplit(" ", 1)[0].rstrip(_AROUND_WORDS) + "\u2026"
    return said[:1].upper() + said[1:]


def mostly_in(request: str, text: str, *, called: Collection[str] = ()) -> bool:
    """Whether a longer text, like the instructions of a routine, speaks of what this request asks for."""
    wanted, there = _words(request, called), _words(text, called)
    found = sum(any(_same_word(word, each) for each in there) for word in wanted)
    return bool(wanted) and found >= _MOSTLY * len(wanted)


def _plain(text: str) -> str:
    """The same letters for the same text, however it was typed: Eastern digits, curly apostrophes, hidden marks."""
    letters = unicodedata.normalize("NFC", text).translate(_ONE_LETTER)
    shown = (each for each in letters if unicodedata.category(each) != "Cf")
    return "".join(str(unicodedata.decimal(each)) if each.isdecimal() else each for each in shown)


def _said(text: str, called: Collection[str]) -> list[str]:
    """Its words as they were written, without the nice ones and without "Hi Nova, can you" and "thanks" around them.
    In the middle those say something: "say hi to the team"."""
    written = [raw for raw in _plain(text).split() if _bare(raw)]
    plain = [_bare(raw).lstrip("@") for raw in written]
    bot = [tuple(_bare(name).split()) for name in called if _bare(name)]
    first = _how_many(plain, [*_AT_THE_START, *bot])
    rest = plain[first:][::-1]
    last = len(plain) - _how_many(rest, [phrase[::-1] for phrase in (*_AT_THE_END, *bot)])
    return [raw for raw, word in zip(written[first:last], plain[first:last], strict=True) if word not in _NICE]


def _how_many(words: Sequence[str], phrases: Collection[tuple[str, ...]]) -> int:
    """How many words in a row, from the first on, are such phrases."""
    at = 0
    while found := next((each for each in phrases if tuple(words[at : at + len(each)]) == each), None):
        at += len(found)
    return at


def _words(text: str, called: Collection[str]) -> list[_Word]:
    words: list[_Word] = []
    begins = True  # there, a capital letter says nothing
    for raw in _said(text, called):
        word = _bare(raw)
        if word not in _ARTICLES:
            is_a_name = not begins and any(map(str.isupper, raw))
            words.append(_Word(word, exact=is_a_name or not word.isalpha() or has_no_spaces(word)))
        begins = _ENDS_A_SENTENCE.search(raw) is not None
    return words


def _bare(raw: str) -> str:
    """One word in small letters, without the signs around it: "e-mails" is "emails", ">" stays. Empty: only signs."""
    word = raw.strip(_AROUND_WORDS).lower()
    if "@" not in word and "/" not in word:
        word = re.sub(r"(?<=[^\W\d_])['-](?=[^\W\d_])", "", word)
    kinds = {unicodedata.category(each) for each in word}
    return word if any(kind[0] in "LN" or kind in ("Sm", "Sc") for kind in kinds) else ""


def _counts_for(word: str) -> int:
    """How many words it is: more than one in a text that has no spaces."""
    return max(1, weight(word) // PIECE) if has_no_spaces(word) else 1


def _same_word(one: _Word, other: _Word) -> bool:
    return one.text == other.text or (not (one.exact or other.exact) and _is_a_slip(one.text, other.text))


def _is_a_slip(one: str, other: str) -> bool:
    """Two letters swapped, one left out, or the key beside it; or one of them and several ("email", "emails"). Never
    the first letter ("paid", "unpaid") nor the last, where names and forms differ ("simon", "simone"). A slip in a
    short word makes another word too easily."""
    one, other = one.replace("z", "s"), other.replace("z", "s")  # "summarize" is "summarise"
    longer, ones, others = max(len(one), len(other)), one.removesuffix("s"), other.removesuffix("s")
    if ones == others:
        return longer > 4
    start = _same_letters(one, other)
    end = min(_same_letters(one[::-1], other[::-1]), min(len(one), len(other)) - start)
    if not start or not end or {ones, others} in _TWO_WORDS:
        return False
    here, there = one[start : len(one) - end], other[start : len(other) - end]
    if len(here) == len(there) == 2:
        return longer > 3 and here == there[::-1]
    return longer > 5 and (len(here) + len(there) == 1 or here + there in _BESIDE)


def _same_letters(one: str, other: str) -> int:
    """How many letters in a row, from the first on."""
    differs = (at for at, (a, b) in enumerate(zip(one, other, strict=False)) if a != b)
    return next(differs, min(len(one), len(other)))


def _one_part_moved(first: Sequence[_Word], second: Sequence[_Word]) -> bool:
    """ "Yesterday's emails, summarise": the same words, with one part of them somewhere else. "From German to English"
    and "from English to German" aren't, and names and numbers keep their order."""
    names = {word.text for word in (*first, *second) if word.exact}
    one, other = [word.text for word in first], [word.text for word in second]
    if [word for word in one if word in names] != [word for word in other if word in names]:
        return False
    while one and one[0] == other[0]:
        del one[0], other[0]
    while one and one[-1] == other[-1]:
        del one[-1], other[-1]
    return any(one[at:] + one[:at] == other for at in range(1, len(one)))
