"""A bot's Markdown, for messaging apps that don't show all of it: where its tables are, where it can be cut, and how it
reads without any formatting."""

import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass

_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_LINE_UNDER_HEADS = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")
_BETWEEN_CELLS = re.compile(r"(?<!\\)\|")
_HEADING = re.compile(r"^ {0,3}#{1,6}\s+(.*?)(?:\s+#+)?\s*$")
_CODE = re.compile(r"(`+)(.+?)\1(?!`)")
_LINK = re.compile(r"!?\[([^\]\[]*)\]\((<[^>]*>|[^)\s]+)(?:\s+\"[^\"]*\")?\)")
_MARKS = (  # around words, so `2 * 3 * 4` and `a_b_c` stay as they are
    re.compile(r"\*\*(?!\s)(.+?)(?<!\s)\*\*"),
    re.compile(r"(?<!\w)__(?!\s)(.+?)(?<!\s)__(?!\w)"),
    re.compile(r"~~(?!\s)(.+?)(?<!\s)~~"),
    re.compile(r"(?<![\w*])\*(?![\s*])(.+?)(?<![\s*])\*(?![\w*])"),
    re.compile(r"(?<!\w)_(?![\s_])(.+?)(?<![\s_])_(?!\w)"),
)


@dataclass(frozen=True)
class Table:
    start: int  # its first line
    end: int  # the line after its last
    rows: Sequence[Sequence[str]]  # the heads first

    @property
    def columns(self) -> int:
        return max(len(row) for row in self.rows)

    @property
    def size(self) -> int:
        """The characters in its cells."""
        return sum(len(cell) for row in self.rows for cell in row)


def tables(lines: Sequence[str]) -> Iterator[Table]:
    """Not the ones in code blocks: those are only text."""
    code = _code(lines)
    at = 0
    while at + 1 < len(lines):
        heads, under = lines[at], lines[at + 1]
        if (
            code[at]
            or code[at + 1]
            or "|" not in heads
            or not _LINE_UNDER_HEADS.match(under)
            or len(_cells(heads)) != len(_cells(under))
        ):
            at += 1
            continue
        end = at + 2
        while end < len(lines) and "|" in lines[end] and not code[end]:
            end += 1
        yield Table(at, end, [_cells(heads), *(_cells(line) for line in lines[at + 2 : end])])
        at = end


def replacing_tables(text: str, instead: Callable[[Table], str | None]) -> str:
    """The text with what `instead` says in the place of each table. None: it stays."""
    lines = text.split("\n")
    made: list[str] = []
    done = 0
    for table in tables(lines):
        if (says := instead(table)) is not None:
            made += [*lines[done : table.start], says]
            done = table.end
    return "\n".join([*made, *lines[done:]])


def beginning(text: str, most: int) -> str:
    """Up to the end of a paragraph or a line when there's one near, and never inside a code block."""
    start = text[:most]
    for end in ("\n\n", "\n", " "):
        cut = start.rfind(end)
        if cut > most // 2:
            start = start[:cut]
            break
    return f"{start}\n```" if start.count("```") % 2 else start


def without_formatting(text: str) -> str:
    """The same words. A table's cells stand beside each other, a link's address after it, code as it is."""
    text = replacing_tables(text, lambda table: "\n".join(" · ".join(map(_words, row)) for row in table.rows))
    lines = text.split("\n")
    code = _code(lines)
    return "\n".join(
        line if code[at] else _words(heading[1] if (heading := _HEADING.match(line)) else line)
        for at, line in enumerate(lines)
        if code[at] != "fence"
    )


def _words(line: str) -> str:
    """Without the marks inside a line. What stands in `code` keeps its own."""
    made, done = [], 0
    for found in _CODE.finditer(line):
        made += [_unmarked(line[done : found.start()]), found[2]]
        done = found.end()
    return "".join([*made, _unmarked(line[done:])])


def _unmarked(text: str) -> str:
    text = _LINK.sub(lambda found: _with_address(found[1], found[2].strip("<>")), text)
    for mark in _MARKS:
        text = mark.sub(r"\1", text)
    return text


def _with_address(label: str, address: str) -> str:
    return address if label.strip() in ("", address) else f"{label} ({address})"


def _code(lines: Sequence[str]) -> list[str]:
    """For each line "fence", "code" or nothing."""
    kinds: list[str] = []
    closes = ""
    for line in lines:
        fence = _FENCE.match(line)
        if closes:
            ends = fence and fence[1].startswith(closes) and not line.strip().strip(closes[0])
            kinds.append("fence" if ends else "code")
            closes = "" if ends else closes
        else:
            kinds.append("fence" if fence else "")
            closes = fence[1] if fence else ""
    return kinds


def _cells(line: str) -> list[str]:
    line = line.strip().removeprefix("|")
    if line.endswith("|") and not line.endswith("\\|"):
        line = line[:-1]
    return [cell.strip() for cell in _BETWEEN_CELLS.split(line)]
