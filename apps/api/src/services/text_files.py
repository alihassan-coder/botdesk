"""The text of a bot's files: changing one part of it, and finding words in it. Pure functions, no storage.

A bot writes both the text to change and the pattern to look for, and it may have read something meant to harm
it: so a change happens only where it can't be mistaken, and a pattern gets a few seconds and little memory,
whatever it is. The messages name places (lines), never the file's own words: those came from outside.

Files may be large, so call these in a thread."""

import re
import time
from dataclasses import dataclass, field

import regex
from botdesk_plugin_sdk import NotDone, Retry

SEARCH_SECONDS = 3.0  # for all files together: a pattern can be written so that it never finishes
MAX_MATCHES = 40  # lines shown, of all files together
MATCHES_PER_FILE = 15
SHOWN_CHARS = 160  # of a line, around what was found
# A pattern can take memory for every character it tries (hundreds of MB on a line of 2 MB), so a longer line is
# searched in pieces. They overlap: a match up to OVERLAP_CHARS long is always whole in one of them.
PIECE_CHARS = 10_000
OVERLAP_CHARS = 1_000
MAX_GROUPS = 20  # in one pattern: each takes that memory again
# Patterns that call themselves, (?R), (?1), (?+1), (?&name) or (?P>name), can take any amount on a short line.
_CALLS_ITSELF = re.compile(r"\(\?(?:[R\d&]|[+-](?![A-Za-z])|P(?![<=]))")
_SHOWN_PLACES = 5  # where a text to change stands, when that's more than once
_CLOSE_ENOUGH_CHARS = 5_000  # a longer text isn't looked for in other spacing
_CLOSE_ENOUGH_SECONDS = 1.0
_BEFORE, _BOTH = Retry.other_arguments("before"), Retry.other_arguments("before", "after")


class TextProblem(NotDone):
    """A message for the bot: nothing was changed, or nothing could be looked for."""


def replace_once(text: str, before: str, after: str, *, path: str) -> tuple[str, int]:
    """`text` with `before`, which must fit in it in exactly one place, replaced by `after`; and the line where."""
    before, after = _with_the_files_line_breaks(text, before, after)
    if before == after:
        raise TextProblem("The new text is the same as the old one, so there's nothing to change.", retry=_BOTH)
    places = _places(text, before, most=_SHOWN_PLACES + 1)
    if not places:
        raise TextProblem(f"That text isn't in {path}, so nothing was changed. {_nearly(text, before)}", retry=_BEFORE)
    if len(places) > 1:
        lines = ", ".join(str(line) for _, line in places[:_SHOWN_PLACES])
        times, more = (f"{len(places)}", "") if len(places) <= _SHOWN_PLACES else (f"over {_SHOWN_PLACES}", " and more")
        raise TextProblem(
            f"That text is in {path} {times} times (lines {lines}{more}), so nothing was changed. Give more of the "
            "text around the place you mean, so it fits only there.",
            retry=_BEFORE,
        )
    at, line = places[0]
    return text[:at] + after + text[at + len(before) :], line


def _with_the_files_line_breaks(text: str, before: str, after: str) -> tuple[str, str]:
    """A bot writes plain line breaks, a file from Windows has its own: what goes in gets the file's. In a file
    with both kinds, both stay as given if `before` fits so."""
    windows, breaks = text.count("\r\n"), text.count("\n")
    if not breaks or (0 < windows < breaks and before in text):
        return before, after
    ending = "\r\n" if windows else "\n"
    before, after = (part.replace("\r\n", "\n").replace("\n", ending) for part in (before, after))
    return before, after


def _places(text: str, part: str, *, most: int) -> list[tuple[int, int]]:
    """The first `most` places where `part` fits, overlapping ones too: the position and its line."""
    places: list[tuple[int, int]] = []
    at, line, counted = text.find(part), 1, 0
    while at != -1 and len(places) < most:
        line += text.count("\n", counted, at)
        counted = at
        places.append((at, line))
        at = text.find(part, at + 1)
    return places


def _nearly(text: str, before: str) -> str:
    words = before.split()
    if words and len(before) <= _CLOSE_ENOUGH_CHARS:
        spaced = r"\s++".join(map(re.escape, words))
        try:
            close = regex.search(spaced, text, regex.IGNORECASE, timeout=_CLOSE_ENOUGH_SECONDS, concurrent=True)
        except TimeoutError:
            close = None
        if close:
            start = text.rfind("\n", 0, close.start()) + 1
            line = text.count("\n", 0, start) + 1
            return (
                f"Line {line} has the same words with other spaces, line breaks or capitals: read the file with "
                f"start={start} and copy it exactly."
            )
    return "Read the file again and copy the part to change exactly as it stands there."


@dataclass(frozen=True)
class Match:
    path: str
    line: int
    start: int  # where `text` begins in the file, so the bot can read on from there
    text: str


@dataclass
class Search:
    """One search through several files' texts, within SEARCH_SECONDS. Raises `TextProblem` for a pattern
    that can't be read, or that could take all the server's memory."""

    query: str
    pattern: bool = False
    match_case: bool = False
    matches: list[Match] = field(default_factory=list)
    found: int = 0  # lines that fit, shown or not
    searched: int = 0
    out_of_time: bool = False

    def __post_init__(self) -> None:
        flags = 0 if self.match_case else regex.IGNORECASE
        try:
            self._wanted = regex.compile(self.query if self.pattern else regex.escape(self.query), flags)
        except regex.error as error:
            raise TextProblem(
                f"That pattern can't be read: {error}. Correct it, or leave `pattern` out to look for the words as "
                "they are.",
                retry=Retry.other_arguments("query", "pattern"),
            ) from None
        if self.pattern and (self._wanted.groups > MAX_GROUPS or _calls_itself(self.query)):
            raise TextProblem(
                f"Patterns that call themselves, like (?R) or (?1), or with over {MAX_GROUPS} groups aren't "
                "searched: they can take too much memory. Write a simpler one.",
                retry=Retry.other_arguments("query"),
            )

    def through(self, texts: dict[str, str]) -> "Search":
        """Look through `texts` (path → text), in order. It may use a whole core, so call it in a thread."""
        until = time.monotonic() + SEARCH_SECONDS
        for path, text in texts.items():
            try:
                self._look_in(path, text, until)
            except TimeoutError:
                self.out_of_time = True
                break
            self.searched += 1
        return self

    def _look_in(self, path: str, text: str, until: float) -> None:
        shown = 0
        start = 0
        for number, line in enumerate(text.split("\n"), start=1):
            hit = self._first_in(line.rstrip("\r"), until)
            if hit is not None:
                self.found += 1
                if shown < MATCHES_PER_FILE and len(self.matches) < MAX_MATCHES:
                    shown += 1
                    begin = max(hit - SHOWN_CHARS // 3, 0) if len(line) > SHOWN_CHARS else 0
                    self.matches.append(Match(path, number, start + begin, line[begin : begin + SHOWN_CHARS].rstrip()))
            start += len(line) + 1

    def _first_in(self, line: str, until: float) -> int | None:
        """Where the first match in `line` begins."""
        start = 0
        while True:
            left = until - time.monotonic()
            if left <= 0:
                raise TimeoutError
            end = start + PIECE_CHARS
            hit = self._wanted.search(line, start, end, timeout=left, concurrent=True)
            found = int(hit.start()) if hit else None
            if end >= len(line):
                return found
            start = end - OVERLAP_CHARS
            # One that begins in the overlap is the next piece's: this one can't see what follows it.
            if found is not None and found < start:
                return found


def _calls_itself(pattern: str) -> bool:
    return _CALLS_ITSELF.search(re.sub(r"\\.", "", pattern, flags=re.DOTALL)) is not None
