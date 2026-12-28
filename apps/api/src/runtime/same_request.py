"""Whether two messages of one person ask for the same thing (ADR 0065), as plain text: the same words in the same
order, give or take a slip of the finger, "please" and a greeting. No database and no model here.

Another number, name, date, address or link makes it another request: the order number of last week must not come back
every Monday. Another order does too: "Pay the invoices, don't remind the customers" isn't "Don't pay the invoices,
remind the customers". When in doubt it's another one. What this can't know: two names in small letters that are a slip
apart ("marina", "martina"). The person reads the exact words before anything comes of it."""

import re
import unicodedata
from collections import defaultdict
from collections.abc import Callable, Collection, Sequence
from functools import cache
from itertools import pairwise
from typing import NamedTuple

from src.runtime.chat_words import gives_away, leans_on_the_chat, listed
from src.runtime.lessons import PIECE, has_no_spaces, weight

LEAST_WORDS = 4
MOST_CHARACTERS = 400
_MOSTLY = 0.75  # of a request's words, so many in another text: that speaks of the same thing

_AROUND_WORDS = ".,;:!?()[]{}\"'\u201c\u201d\u201e\u201a\u2018\u2019\u00ab\u00bb\u2026\u060c\u061b\u061f\u06d4"
_AROUND_WORDS += "\u3001\u3002\uff01\uff1f\uff0c*_~`"
_ENDS_A_SENTENCE = re.compile(r"[.!?:\u061f\u06d4]\W*$")
# Written on an Arabic keyboard, Urdu has other letters that look the same.
_ONE_LETTER = {"\u0643": "\u06a9", "\u064a": "\u06cc", "\u0649": "\u06cc", "\u0647": "\u06c1"}
_ONE_LETTER |= {"\u2019": "'", "\u2018": "'", "\u2013": " ", "\u2014": " "}
_OTHER_LETTER = re.compile(f"[{''.join(_ONE_LETTER)}]")
# Nobody sees these (or, in Urdu, writes them on one day and not on the next).
_HIDDEN = re.compile(
    "[\u00ad\u0600-\u0605\u061c\u064b-\u0652\u06dd\u070f\u180e\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff"
    "\ufff9-\ufffb\U000e0001-\U000e007f]"
)
_OTHER_DIGIT = re.compile(r"[^\D0-9]")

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

# A slip in one of these is no slip: without its "not", or with another number, it asks for something else.
_LETTER_FOR_LETTER = listed(
    "not no nor non none never neither nobody nothing nowhere without except unless cannot cant dont doesnt didnt "
    "wont wouldnt shouldnt couldnt isnt arent wasnt werent hasnt havent hadnt mustnt neednt aint "
    "nicht nichts nie niemals niemand kein keine keinen keinem keiner keines keins ohne außer weder noch "
    "nunca jamás nada nadie ningún ninguna ninguno sin ni tampoco excepto salvo "
    "ne pas jamais rien aucun aucune sans sauf personne "
    "na nahi nahin nai mat bina baghair siwaye نہ نہیں مت بغیر بنا سوائے "
    "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
    "eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred thousand million billion "
    "first second third fourth fifth sixth seventh eighth ninth tenth half double twice once "
    "eins ein eine einen zwei drei vier fünf sechs sieben acht neun zehn elf zwölf hundert tausend million "
    "millionen halb halbe hälfte doppelt einmal zweimal dreimal erste zweite dritte vierte fünfte "
    "uno una dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince dieciséis diecisiete "
    "dieciocho diecinueve veinte treinta cuarenta cincuenta sesenta setenta ochenta noventa cien ciento mil "
    "millón millones medio primero segundo tercero cuarto quinto "
    "un une deux trois quatre cinq sept huit neuf dix onze douze treize quatorze quinze seize vingt trente "
    "quarante cinquante soixante cent mille premier première deuxième troisième quatrième cinquième "
    "ek do teen char chaar panch paanch chhe chay saat aath nau das bees sau hazar hazaar lakh crore karor "
    "ایک دو تین چار پانچ چھ سات آٹھ نو دس بیس سو ہزار لاکھ کروڑ"
)
_GERMAN_NUMBER = ("zehn", "zig", "hundert", "tausend")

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


class _Word(NamedTuple):
    text: str
    # A number, a "not", an address or a name: it's the same letter for letter, or it's another one.
    exact: bool


class _Read(NamedTuple):
    raw: str  # as it was written
    word: str  # in small letters, without the signs around it; empty: only signs
    has_capitals: bool
    letter_for_letter: bool  # wherever it stands
    ends_a_sentence: bool


def same_request(one: str, other: str, *, called: Collection[str] = ()) -> bool:
    """`called`: what the bot goes by, which says nothing about the request."""
    return asks_for(one, called=called)(other)


def asks_for(request: str, *, called: Collection[str] = ()) -> Callable[[str], bool]:
    """Whether a text asks for the same as `request`, to be asked about many: a chat's messages of the last weeks."""
    wanted = _words(request, called) if len(request) <= MOST_CHARACTERS else []
    read = cache(_read)  # people use the same words again and again

    def is_the_same(text: str) -> bool:
        if not wanted or len(text) > MOST_CHARACTERS:
            return False
        words = _words(text, called, read)
        return len(words) == len(wanted) and all(map(_same_word, wanted, words))

    return is_the_same


def stands_alone(text: str, *, called: Collection[str] = ()) -> bool:
    """Whether a routine could work from these words, next week too: all it asks for is in them, nothing in them points
    at what was said in the chat, and they name no date that passes. A command (/research) isn't words a routine
    reads."""
    if len(text) > MOST_CHARACTERS or text.lstrip().startswith("/"):
        return False
    plain = _plain(text)
    if _NAMES_A_DATE.search(plain.lower()):
        return False
    said = _said(plain, called)
    if sum(_counts_for(each.word) for each in said) < LEAST_WORDS:
        return False
    return not leans_on_the_chat(plain, " ".join(each.raw for each in said), [each.word for each in said])


def gives_something_away(text: str, *, called: Collection[str] = ()) -> bool:
    """Whether it asks to send, publish, pay or delete something: with a draft in the chat, that could be the draft."""
    return gives_away([each.word for each in _said(_plain(text), called)])


def short_name(request: str, *, called: Collection[str] = (), limit: int = 60) -> str:
    """What to call it: its first words, without the nice ones."""
    said = " ".join(each.raw for each in _said(_plain(request), called)).strip(_AROUND_WORDS)
    if len(said) > limit:
        said = said[:limit].rsplit(" ", 1)[0].rstrip(_AROUND_WORDS) + "\u2026"
    return said[:1].upper() + said[1:]


def mostly_in(request: str, text: str, *, called: Collection[str] = ()) -> bool:
    """Whether a longer text, like the instructions of a routine, speaks of what this request asks for."""
    wanted = _words(request, called)
    there: defaultdict[str, set[_Word]] = defaultdict(set)
    for word in _words(text, called):
        there[_first_letter(word.text)].add(word)  # the same but for a slip: with the same first letter
    found = sum(any(_same_word(word, each) for each in there[_first_letter(word.text)]) for word in wanted)
    return bool(wanted) and found >= _MOSTLY * len(wanted)


def _plain(text: str) -> str:
    """The same letters for the same text, however it was typed: Eastern digits, curly apostrophes, hidden marks."""
    if text.isascii():
        return text
    letters = _OTHER_LETTER.sub(lambda other: _ONE_LETTER[other[0]], unicodedata.normalize("NFC", text))
    letters = _HIDDEN.sub("", letters)
    return _OTHER_DIGIT.sub(lambda digit: str(unicodedata.decimal(digit[0])), letters)


def _said(plain: str, called: Collection[str], read: Callable[[str], _Read] | None = None) -> list[_Read]:
    """Its words, without the nice ones and without "Hi Nova, can you" and "thanks" around them. In the middle those
    say something: "say hi to the team"."""
    written = [each for each in map(read or _read, plain.split()) if each.word]
    words = [each.word.lstrip("@") for each in written]
    bot = [tuple(_bare(name).split()) for name in called if _bare(name)]
    first = _how_many(words, [*_AT_THE_START, *bot])
    rest = words[first:][::-1]
    last = len(words) - _how_many(rest, [phrase[::-1] for phrase in (*_AT_THE_END, *bot)])
    kept = zip(written[first:last], words[first:last], strict=True)
    return [each for each, word in kept if word not in _NICE]


def _how_many(words: Sequence[str], phrases: Collection[tuple[str, ...]]) -> int:
    """How many words in a row, from the first on, are such phrases."""
    at = 0
    while found := next((each for each in phrases if tuple(words[at : at + len(each)]) == each), None):
        at += len(found)
    return at


def _words(text: str, called: Collection[str], read: Callable[[str], _Read] | None = None) -> list[_Word]:
    words: list[_Word] = []
    begins = True  # there, a capital letter says nothing
    for each in _said(_plain(text), called, read):
        if each.word not in _ARTICLES:
            words.append(_Word(each.word, each.letter_for_letter or (each.has_capitals and not begins)))
        begins = each.ends_a_sentence
    return words


def _read(raw: str) -> _Read:
    word = _bare(raw)
    exact = word in _LETTER_FOR_LETTER or not word.isalpha() or word.endswith(_GERMAN_NUMBER) or has_no_spaces(word)
    ends = not raw[-1].isalnum() and _ENDS_A_SENTENCE.search(raw) is not None
    return _Read(raw, word, raw != raw.lower(), exact, ends)


def _bare(raw: str) -> str:
    """One word in small letters, without the signs around it: "e-mails" is "emails", ">" stays. Empty: only signs."""
    word = raw.strip(_AROUND_WORDS).lower()
    if word.isalnum():
        return word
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
    if abs(len(one) - len(other)) > 1 or _first_letter(one) != _first_letter(other):
        return False
    half = (min(len(one), len(other)) - 2) // 2  # one slip leaves the letters before it or after it as they were
    if half > 0 and "z" not in one + other and one[:half] != other[:half] and one[-half:] != other[-half:]:
        return False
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


def _first_letter(word: str) -> str:
    return "s" if word[0] == "z" else word[0]


def _same_letters(one: str, other: str) -> int:
    """How many letters in a row, from the first on."""
    differs = (at for at, (a, b) in enumerate(zip(one, other, strict=False)) if a != b)
    return next(differs, min(len(one), len(other)))
