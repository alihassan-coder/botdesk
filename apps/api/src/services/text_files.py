"""The text of a bot's files: changing one part of it, and finding words in it. Pure functions, no storage.

A bot writes both the text to change and the pattern to look for, and it may have read something meant to harm
it: so a change happens only where it can't be mistaken, and a pattern gets a few seconds, whatever it is.
The messages name places (lines), never the file's own words: those came from outside."""

import re
import time
from dataclasses import dataclass, field

import regex
from botdesk_plugin_sdk import NotDone, Retry

SEARCH_SECONDS = 3.0  # for all files together: a pattern can be written so that it never finishes
MAX_MATCHES = 40  # lines shown, of all files together
MATCHES_PER_FILE = 15
SHOWN_CHARS = 160  # of a line, around what was found
_CLOSE_ENOUGH_CHARS = 5_000  # a longer text isn't looked for in other spacing
_BEFORE, _BOTH = Retry.other_arguments("before"), Retry.other_arguments("before", "after")


class TextProblem(NotDone):
    """A message for the bot: nothing was changed, or nothing could be looked for."""


def replace_once(text: str, before: str, after: str, *, path: str) -> tuple[str, int]:
    """`text` with `before`, which must stand in it exactly once, replaced by `after`; and the line where."""
    if before == after:
        raise TextProblem("The new text is the same as the old one, so there's nothing to change.", retry=_BOTH)
    if "\r\n" in text and before not in text:  # a file from Windows: the bot reads and writes plain line breaks
        before, after = _windows_lines(before), _windows_lines(after)
    count = text.count(before)
    if count == 1:
        at = text.index(before)
        return text[:at] + after + text[at + len(before) :], _line_of(text, at)
    if count > 1:
        lines = _lines_of(text, before)
        where = f"{', '.join(map(str, lines[:5]))}{' and more' if len(lines) > 5 else ''}"
        raise TextProblem(
            f"That text is in {path} {count} times (lines {where}), so nothing was changed. Give more of the text "
            "around the place you mean, so it fits only there.",
            retry=_BEFORE,
        )
    raise TextProblem(f"That text isn't in {path}, so nothing was changed. {_nearly(text, before)}", retry=_BEFORE)


def _windows_lines(text: str) -> str:
    return re.sub(r"\r?\n", "\r\n", text)


def _nearly(text: str, before: str) -> str:
    words = before.split()
    if words and len(before) <= _CLOSE_ENOUGH_CHARS:
        close = re.search(r"\s+".join(map(re.escape, words)), text, re.IGNORECASE)
        if close:
            start = text.rfind("\n", 0, close.start()) + 1
            return (
                f"Line {_line_of(text, close.start())} has the same words with other spaces, line breaks or capitals: "
                f"read the file with start={start} and copy it exactly."
            )
    return "Read the file again and copy the part to change exactly as it stands there."


def _line_of(text: str, at: int) -> int:
    return text.count("\n", 0, at) + 1


def _lines_of(text: str, part: str) -> list[int]:
    lines, at = [], text.find(part)
    while at != -1:
        lines.append(_line_of(text, at))
        at = text.find(part, at + len(part))
    return lines


@dataclass(frozen=True)
class Match:
    path: str
    line: int
    start: int  # where `text` begins in the file, so the bot can read on from there
    text: str


@dataclass
class Search:
    """One search through several files' texts, within SEARCH_SECONDS. Raises `TextProblem` for a pattern
    that can't be read."""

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
            left = until - time.monotonic()
            if left <= 0:
                raise TimeoutError
            hit = self._wanted.search(line.rstrip("\r"), timeout=left, concurrent=True)
            if hit is not None:
                self.found += 1
                if shown < MATCHES_PER_FILE and len(self.matches) < MAX_MATCHES:
                    shown += 1
                    begin = max(hit.start() - SHOWN_CHARS // 3, 0) if len(line) > SHOWN_CHARS else 0
                    self.matches.append(Match(path, number, start + begin, line[begin : begin + SHOWN_CHARS].rstrip()))
            start += len(line) + 1
