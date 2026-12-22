"""Are the reply's sources real? (ADR 0041 §1, no model involved.)

`check_sources` takes the reply and the run's tool records and says:

- for each **link** in the reply, whether a tool opened it in this run, an outside answer held it, or the
  bot had it from the chat or its own files; else nobody saw it: it came out of the model's head;
- for each **number and quoted passage next to a link**, whether it is on the page behind that very link;
- for a **passage said to come from somewhere** without a link ("the page says …"), whether it is anywhere
  in what the run read. Wording the bot suggests ("you could write: …") isn't a quote from anywhere.

Only what came from outside BotDesk is proof. What the bot wrote, saved or was told is not: a number it
made up, saved in a file and read back is still made up.

It forgives how things are written (spacing, case, curly quotes, `www.`, a slash at the end, tracking
parameters, "1,420.50" for "1.420,50", "1.2 million" for 1,234,567) and never what they say. It looks at
sources only when BotDesk saw everything the run read: a local agent's pages stay on its computer, so
there it says nothing.
"""

import re
import unicodedata
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal
from urllib.parse import parse_qsl, unquote, urlsplit

# opened: a tool went there; returned: an outside answer held it; known: from the chat, or a file it was given.
LinkState = Literal["opened", "returned", "known", "not_seen"]
ClaimKind = Literal["quote", "number"]

MAX_LINKS = 20
MAX_CLAIMS = 20
MIN_QUOTE_WORDS = 4  # shorter ones are names, titles and scare quotes
SMALL_NUMBER = 12  # "3 options": counting words, not facts to look up


@dataclass(frozen=True)
class ToolRecord:
    """One tool call that worked, as the run's record has it."""

    tool: str
    risk: str
    args: dict[str, Any] = field(default_factory=dict)
    result: dict[str, Any] = field(default_factory=dict)
    outside: bool = False  # its answer is text from outside BotDesk: the only kind that proves anything


@dataclass(frozen=True)
class LinkCheck:
    url: str
    state: LinkState


@dataclass(frozen=True)
class ClaimCheck:
    kind: ClaimKind
    text: str  # as the reply has it
    found: bool
    url: str | None = None  # the link it stands next to


@dataclass(frozen=True)
class SourceCheck:
    links: tuple[LinkCheck, ...] = ()
    claims: tuple[ClaimCheck, ...] = ()

    @property
    def seen(self) -> tuple[LinkCheck, ...]:
        return tuple(link for link in self.links if link.state in ("opened", "returned"))

    @property
    def not_seen(self) -> tuple[LinkCheck, ...]:
        return tuple(link for link in self.links if link.state == "not_seen")

    @property
    def not_found(self) -> tuple[ClaimCheck, ...]:
        return tuple(claim for claim in self.claims if not claim.found)


def check_sources(
    reply: str,
    records: Sequence[ToolRecord],
    *,
    given: str = "",
    sees_everything: bool = True,
    this_year: int | None = None,
) -> SourceCheck:
    """`given`: what the bot was told (the chat, its instructions, a teammate's answer): no proof, but no
    invention either. `sees_everything`: False when part of the work happened where BotDesk can't look (a
    local agent): then it says nothing, for or against. `this_year` needs no source."""
    if not sees_everything:
        return SourceCheck()
    prose = _CODE.sub(" ", reply)
    read = _Read.of(records, given)
    links = _link_checks(prose, read)
    if not records:  # nothing was read, so there's nothing to hold a passage against
        return SourceCheck(links=links)
    # Links it was given, or used in a command: BotDesk never saw what's behind them, so it can't say.
    unseen = {_address(link.url) for link in links if link.state == "known"}
    return SourceCheck(links=links, claims=tuple(_claims(prose, read, unseen, this_year))[:MAX_CLAIMS])


# Links

_CODE = re.compile(r"```.*?(?:```|\Z)|~~~.*?(?:~~~|\Z)|`[^`\n]*`", re.DOTALL)
_MD_LINK = re.compile(r"!?\[([^\]]*)\]\(\s*<?(https?://(?:[^\s()<>]|\([^\s()<>]*\))+)>?(?:\s+[\"'(][^)]*)?\)", re.I)
_BARE_LINK = re.compile(r"https?://[^\s<>\"“”|\\^`{}]+", re.I)
_ONE_LINK = re.compile(r"https?://[^\s<>\"]+", re.I)
_TRACKING = re.compile(r"^(utm_\w+|gclid|fbclid|msclkid|mc_[ce]id|igshid|ref_src|srsltid)$", re.I)


def _trim(url: str) -> str:
    """A bare link without the sentence's punctuation, and without a bracket that isn't its own."""
    while url:
        last = url[-1]
        if last in ".,;:!?'*_]" or (last == ")" and url.count(")") > url.count("(")):
            url = url[:-1]
        else:
            break
    return url


def _urls(text: str) -> Iterator[str]:
    """Every web address in `text`, in order (a Markdown link's target counts once)."""
    for match in _BARE_LINK.finditer(text):
        yield _trim(match.group(0))


def _address(url: str) -> str:
    """One spelling per page: no scheme, `www.`, default port, fragment, last slash or tracking."""
    try:
        parts = urlsplit(url.strip())
        host = (parts.hostname or "").removeprefix("www.").rstrip(".")
        port = f":{parts.port}" if parts.port not in (None, 80, 443) else ""
    except ValueError:
        return url.strip().casefold()
    path = unquote(parts.path).rstrip("/")
    query = sorted((k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not _TRACKING.match(k))
    return f"{host}{port}{path}" + ("?" + "&".join(f"{k}={v}" for k, v in query) if query else "")


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, int | float) and not isinstance(value, bool):
        yield str(value)
    elif isinstance(value, dict):
        for inner in value.values():
            yield from _strings(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _strings(inner)


def _dicts(value: Any) -> Iterator[dict[str, Any]]:
    if isinstance(value, dict):
        yield value
        for inner in value.values():
            yield from _dicts(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _dicts(inner)


def _own_addresses(values: dict[str, Any]) -> set[str]:
    """The addresses these fields are about: a field that holds one web address and nothing else."""
    return {_address(text) for text in values.values() if isinstance(text, str) and _ONE_LINK.fullmatch(text.strip())}


# What a tool says about its own answer, not what the page says.
_ABOUT_THE_ANSWER = frozenset({"next_start", "more_text_from", "start", "status", "note", "query"})


def _on_the_page(answer: dict[str, Any]) -> list[str]:
    """What the page itself says. Its address isn't: a year in a link confirms nothing."""
    said = {key: value for key, value in answer.items() if key not in _ABOUT_THE_ANSWER}
    return [text for text in _strings(said) if not _ONE_LINK.fullmatch(text.strip())]


# Tools that change something and answer with the page they landed on. (Not typing into one: the page then
# shows the bot's own words.)
_SHOWS_A_PAGE = frozenset({"browser.click"})


@dataclass
class _Read:
    """Everything the run read, by where it came from."""

    opened: set[str] = field(default_factory=set)
    returned: set[str] = field(default_factory=set)
    known: set[str] = field(default_factory=set)  # from the chat, or a file the bot didn't write now
    pages: dict[str, list[str]] = field(default_factory=dict)  # address → the text that came with it
    everything: list[str] = field(default_factory=list)  # all of it, the bot's own writing too

    @classmethod
    def of(cls, records: Sequence[ToolRecord], given: str) -> "_Read":
        read = cls(known={_address(url) for url in _urls(given)}, everything=[given])
        wrote: set[str] = set()  # by the bot so far: seeing its own words again is no source
        for record in records:
            answer = list(_strings(record.result))
            read.everything += [*answer, *(_strings(record.args) if record.risk != "read" else ())]
            addresses = {_address(url) for text in answer for url in _urls(text)} - wrote
            if record.risk != "read":
                in_a_command = {_address(url) for text in _strings(record.args) for url in _urls(text)}
                read.known |= in_a_command if record.tool.startswith("computer.") else _own_addresses(record.args)
                wrote |= {_address(url) for text in _strings(record.args) for url in _urls(text)}
            if record.risk != "read" and record.tool not in _SHOWS_A_PAGE:
                continue
            if not record.outside:  # its files, its team: someone may have put it there, or the bot itself
                read.known |= addresses
                continue
            read.returned |= addresses
            went_to = _own_addresses(record.args) | _own_addresses(record.result)
            read.opened |= went_to
            for address in went_to:
                read.pages.setdefault(address, []).extend(_on_the_page(record.result))
            for item in _dicts([value for value in record.result.values() if isinstance(value, dict | list)]):
                for address in _own_addresses(item):  # a search result: what it says about that page
                    read.pages.setdefault(address, []).extend(_on_the_page(item))
        return read


def _link_checks(prose: str, read: _Read) -> tuple[LinkCheck, ...]:
    sites = {address.split("/")[0].split("?")[0] for address in read.opened | read.returned}
    checks: dict[str, LinkCheck] = {}
    for url in _urls(prose):
        address = _address(url)
        if not address or address in checks:
            continue
        state: LinkState = "not_seen"
        if address in read.opened:
            state = "opened"
        elif address in read.returned:
            state = "returned"
        elif address in read.known or address in sites:  # a site's front page, when a page of it was read
            state = "known"
        checks[address] = LinkCheck(url=url, state=state)
    return tuple(checks.values())[:MAX_LINKS]


# Passages and numbers

_QUOTED = re.compile(r"“([^“”]{12,600})”|«([^«»]{12,600})»|(?<![\w\"])\"([^\"\n]{12,600})\"(?!\w)")
_BLOCK_QUOTE = re.compile(r"(?:^[ \t]*>[^\n]*(?:\n|\Z))+", re.MULTILINE)
_GAP = re.compile(r"\[?(?:…|\.\.\.)\]?")
_INSERTED = re.compile(r"\[[^\]]{1,40}\]")  # "the [new] price": the writer's own word in a quote
_SENTENCE_END = re.compile(r"(?<=[.!?])[\"”)]*\s+(?=[\"“(\[A-Z0-9])")
_WORD = re.compile(r"\w+")
_APOSTROPHES = re.compile("['\u2019]")
_SAID = re.compile(
    r"\b(says?|said|states?|stated|writes|wrote|written|reads|quotes?|quoted|quoting|according to|notes|noted|"
    r"reports?|reported|describes?|described|calls|called|puts it)\b",
    re.IGNORECASE,
)


def _claims(prose: str, read: _Read, unseen: set[str], this_year: int | None) -> Iterator[ClaimCheck]:
    seen: set[tuple[str, str, str | None]] = set()
    pages = {address: plain_words(" ".join(texts)) for address, texts in read.pages.items()}
    everything = plain_words(" ".join(read.everything))
    for passage in _quotes(prose):
        url = passage.urls[0] if passage.urls else None
        if ("quote", passage.text, url) in seen:
            continue
        seen.add(("quote", passage.text, url))
        if any(_address(link) not in unseen for link in passage.urls):
            on_page = any(has_passage(pages.get(_address(link), ""), passage.text) for link in passage.urls)
            yield ClaimCheck("quote", passage.text, on_page, url)
        elif not has_passage(everything, passage.text):
            # Found somewhere proves nothing without a link: only an invention is worth saying.
            yield ClaimCheck("quote", passage.text, False)
    facts = {address: _Numbers.of(texts) for address, texts in read.pages.items()}
    for number, urls in _numbers_by_links(prose):
        if ("number", number.text, urls[0]) in seen or this_year in number.values:
            continue
        if all(_address(url) in unseen for url in urls):
            continue
        seen.add(("number", number.text, urls[0]))
        there = [facts[address] for url in urls if (address := _address(url)) in facts]
        yield ClaimCheck("number", number.text, any(page.hold(number) for page in there), urls[0])


def plain_words(text: str) -> str:
    """Words only: case, spacing, quote marks, dashes and Markdown marks don't matter."""
    text = unicodedata.normalize("NFKC", text)
    text = _MD_LINK.sub(lambda match: match.group(1), text)
    return " ".join(_WORD.findall(_APOSTROPHES.sub("", text.casefold().replace("_", " "))))


@dataclass(frozen=True)
class _Passage:
    text: str  # as one line
    urls: tuple[str, ...]  # the links it stands next to


def _quotes(prose: str) -> Iterator[_Passage]:
    """The passages the reply says come from somewhere."""
    passages: list[tuple[int, str, str]] = []  # (where, passage, what stands around it)
    for block in _BLOCK_QUOTE.finditer(prose):
        before, after = prose[: block.start()].rstrip(), prose[block.end() :].lstrip()
        inside = " ".join(_urls(block.group(0)))
        around = f"{before.rsplit(chr(10), 1)[-1]} {after.split(chr(10), 1)[0]} {inside}"
        text = re.sub(r"^[ \t]*>[ \t]?", "", block.group(0), flags=re.MULTILINE)
        passages.append((block.start(), _MD_LINK.sub(" ", text), around))
    blocked = [block.span() for block in _BLOCK_QUOTE.finditer(prose)]
    for quote in _QUOTED.finditer(prose):
        if any(start <= quote.start() < end for start, end in blocked):
            continue
        line_start, line_end = prose.rfind("\n", 0, quote.start()) + 1, prose.find("\n", quote.end())
        around = prose[line_start : quote.start()] + " " + prose[quote.end() : line_end if line_end >= 0 else None]
        passages.append((quote.start(), next(group for group in quote.groups() if group), around))
    for _, passage, around in sorted(passages):
        shown = " ".join(passage.split()).strip(' "“”')
        urls = tuple(_urls(around))
        if (urls or _SAID.search(around)) and len(plain_words(shown).split()) >= MIN_QUOTE_WORDS:
            yield _Passage(shown, urls)


def has_passage(haystack: str, quote: str) -> bool:
    """Every piece of the quote (it may leave parts out with "…") is there, in order. `haystack` as
    `plain_words` gives it."""
    padded, start = f" {haystack} ", 0
    for piece in _GAP.split(_INSERTED.sub("…", quote)):
        words = plain_words(piece)
        if not words:
            continue
        at = padded.find(f" {words} ", start)
        if at < 0:
            return False
        start = at + len(words) + 1
    return True


@dataclass(frozen=True)
class _Number:
    text: str
    values: frozenset[Decimal]  # "1.420" is 1420 or 1.42: either may be meant
    step: Decimal  # what its last digit stands for: 100,000 in "1.2 million"
    about: bool  # "about 1,400"
    may_round: bool


_SPACES = " \u00a0\u202f\u2009"
_BETWEEN_THOUSANDS = f"[{_SPACES}'\u2019]"  # 1 420, 1'420
_NUMBER = re.compile(
    rf"(?P<about>\b(?:about|around|roughly|nearly|almost|over|under|approximately|some|ca\.?)\s+|[~≈]\s?)?"
    rf"(?:(?P<money>[$€£¥₹]\s?|\b(?:USD|EUR|GBP|PKR|INR|Rs\.?)\s?)|(?<![\w.]))"
    rf"(?P<digits>\d{{1,3}}(?:{_BETWEEN_THOUSANDS}\d{{3}})+(?:[.,]\d+)?|\d+(?:[.,]\d+)*)"
    rf"(?:[{_SPACES}-]?(?P<scale>thousand|million|billion|trillion|bn|mn|k|m|b|tn)\b)?"
    rf"(?P<percent>\s?(?:%|percent\b|per cent\b))?",
    re.IGNORECASE,
)
_SCALES = {
    "thousand": 3, "k": 3, "million": 6, "mn": 6, "m": 6, "billion": 9, "bn": 9, "b": 9, "trillion": 12, "tn": 12,
}  # fmt: skip


_ENGLISH = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")  # 1,420.50
_EUROPEAN = re.compile(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+,(?!\d{3}\Z)\d+")  # 1.420,50


def _readings(digits: str) -> list[Decimal]:
    """What the digits may stand for: "1.420" is 1.42 or 1420. Anything else with several separators
    is a list or a date ("22.12.2026"): each part counts."""
    found = []
    if _ENGLISH.fullmatch(digits):
        found.append(Decimal(digits.replace(",", "")))
    if _EUROPEAN.fullmatch(digits):
        found.append(Decimal(digits.replace(".", "").replace(",", ".")))
    return found or [Decimal(part) for part in re.split(r"[.,]", digits)]


def _read_number(match: re.Match[str]) -> _Number:
    digits = re.sub(_BETWEEN_THOUSANDS, "", match["digits"])
    unit = match["scale"] or ""
    # "5 m" is five metres as often as five million: a small m or b says nothing.
    scale = 0 if unit in ("m", "b") else _SCALES.get(unit.lower(), 0)
    readings = _readings(digits)
    about = match["about"] is not None
    places = 0
    if len(readings) == 1:
        exponent = int(readings[0].as_tuple().exponent)
        zeros = len(digits) - len(digits.rstrip("0")) if about and exponent == 0 else 0
        places = exponent + zeros  # "about 1,400" stands for its last digit that isn't 0
    step = Decimal(10) ** (scale + places)
    text = " ".join(match.group(0).removeprefix(match["about"] or "").split())
    return _Number(
        text,
        frozenset(value.scaleb(scale) for value in readings),
        step,
        about,
        may_round=about or scale > 0 or step <= 1,
    )


class _Numbers:
    """Every number in what the run read, however each was written."""

    def __init__(self, values: set[Decimal]) -> None:
        self.values = values

    @classmethod
    def of(cls, texts: Iterable[str]) -> "_Numbers":
        values: set[Decimal] = set()
        for text in texts:
            for match in _NUMBER.finditer(unicodedata.normalize("NFKC", text)):
                values |= _read_number(match).values
                # "12 300" in a table may be two cells.
                values |= {Decimal(part) for part in re.split(_BETWEEN_THOUSANDS, match["digits"]) if part.isdecimal()}
        return cls(values)

    def hold(self, number: _Number) -> bool:
        if number.values & self.values:
            return True
        if any(1900 <= value <= 2100 and value % 100 in self.values for value in number.values):
            return True  # "12/22/26" for 2026
        return number.may_round and any(
            _stands_for(said, value, number) for said in number.values for value in self.values
        )


def _stands_for(said: Decimal, value: Decimal, number: _Number) -> bool:
    """`said` is `value` rounded to the last digit it gives ("about": anywhere within that digit)."""
    off = abs(said - value)
    return off < number.step if number.about else off * 2 <= number.step


def _numbers_by_links(prose: str) -> Iterator[tuple[_Number, list[str]]]:
    """Numbers in the sentence (or table row, or list item) a link stands in."""
    for line in _BLOCK_QUOTE.sub("\n", prose).splitlines():
        if not _BARE_LINK.search(line):
            continue
        sentences = _SENTENCE_END.split(re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", line))
        for index, sentence in enumerate(sentences):
            urls = list(_urls(sentence))
            if not urls:
                continue
            said = _words_of(sentence)
            if index and len(_WORD.findall(said)) < 4:  # "(Source: …)": it backs the sentence before
                said = f"{_words_of(sentences[index - 1])} {said}"
            for match in _NUMBER.finditer(unicodedata.normalize("NFKC", said)):
                number = _read_number(match)
                if not _just_counting(match, number):
                    yield number, urls


def _words_of(sentence: str) -> str:
    return _BARE_LINK.sub(" ", _MD_LINK.sub(lambda match: match.group(1), sentence))


def _just_counting(match: re.Match[str], number: _Number) -> bool:
    has_unit = match["money"] or match["percent"] or match["scale"] not in (None, "m", "b")
    return not has_unit and all(value <= SMALL_NUMBER and value % 1 == 0 for value in number.values)
