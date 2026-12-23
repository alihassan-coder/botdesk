"""Changing and searching a text (`services/text_files.py`), whatever its size and whatever a bot looks for.
Through the bot's tools: `test_file_tools.py`."""

from typing import Any

import pytest

from src.services.text_files import OVERLAP_CHARS, PIECE_CHARS, Search, TextProblem, replace_once


class Read(str):
    """A text that counts how much of it was looked through."""

    characters = 0

    def count(self, part: str, start: Any = 0, end: Any = None) -> int:
        type(self).characters += (len(self) if end is None else end) - start
        return super().count(part, start, end)

    def find(self, part: str, start: Any = 0, end: Any = None) -> int:
        at = super().find(part, start, end)
        type(self).characters += (len(self) if at == -1 else at) - start
        return at


def test_a_text_that_is_there_thousands_of_times_is_read_a_few_times_at_most() -> None:
    text = Read("inv-1,Acme,paid\n" * 25_000)
    with pytest.raises(TextProblem, match=r"over 5 times \(lines 1, 2, 3, 4, 5 and more\), so nothing was changed"):
        replace_once(text, "paid", "open", path="invoices.csv")
    assert Read.characters < 5 * len(text)


def test_a_text_in_a_few_places_is_counted_and_each_line_named() -> None:
    with pytest.raises(TextProblem, match=r"in a\.md 3 times \(lines 1, 3, 3\)"):
        replace_once("total\n\ntotal and total", "total", "sum", path="a.md")


def test_a_text_that_fits_twice_by_overlapping_isnt_there_once() -> None:
    with pytest.raises(TextProblem, match=r"2 times \(lines 1, 2\)"):
        replace_once("x\n\n\ny", "\n\n", "\n", path="a.md")


@pytest.mark.parametrize(
    ("text", "before", "after", "changed"),
    [
        ("one\r\ntwo\r\n", "two", "two\nthree", "one\r\ntwo\r\nthree\r\n"),
        ("one\r\ntwo\r\n", "one\ntwo", "1\r\n2", "1\r\n2\r\n"),
        ("one\ntwo\n", "one\r\ntwo", "1\r\n2", "1\n2\n"),
        ("one\r\ntwo\nthree", "two\nthree", "2\n3", "one\r\n2\n3"),  # both kinds: as given
        ("one\r\ntwo\nthree", "one\ntwo", "1\n2", "1\r\n2\nthree"),
        ("one", "one", "1\r\n2", "1\r\n2"),  # none yet
    ],
)
def test_what_goes_in_gets_the_files_own_line_breaks(text: str, before: str, after: str, changed: str) -> None:
    assert replace_once(text, before, after, path="a.txt")[0] == changed


def test_a_change_of_line_breaks_only_is_no_change() -> None:
    with pytest.raises(TextProblem, match="nothing to change"):
        replace_once("one\r\ntwo\r\n", "one\r\ntwo", "one\ntwo", path="a.txt")


class Watched:
    """The compiled pattern, and how much text each try could look at."""

    def __init__(self, pattern: Any) -> None:
        self.pattern = pattern
        self.pieces: list[int] = []

    def search(self, line: str, start: int = 0, end: int | None = None, **limits: Any) -> Any:
        self.pieces.append(min(len(line), len(line) if end is None else end) - start)
        return self.pattern.search(line, start, end, **limits)


def _starts(query: str, line: str, *, pattern: bool = True) -> list[int]:
    """Where the shown part of each match begins."""
    return [match.start for match in Search(query, pattern=pattern).through({"a.txt": line}).matches]


def test_a_long_line_is_searched_in_pieces_so_a_pattern_cant_take_all_memory() -> None:
    search = Search(r"(b|bb)+c", pattern=True)
    watched = search._wanted = Watched(search._wanted)
    search.through({"a.json": "short\n" + "a" * 100_000})
    assert max(watched.pieces) == PIECE_CHARS and sum(watched.pieces) > 100_000


CUT = PIECE_CHARS  # where the first piece ends


def test_a_match_across_a_cut_is_found() -> None:
    for place in range(CUT - 7, CUT + 2):
        line = "x" * place + "needle" + "x" * 30_000
        assert len(_starts("needle", line, pattern=False)) == 1, place
    long = "x" * (CUT - 5) + "<" + "n" * (OVERLAP_CHARS - 2) + ">" + "x" * 30_000
    assert len(_starts("<n+>", long)) == 1


def test_a_cut_isnt_the_end_or_the_start_of_the_line() -> None:
    line = "x" * (CUT - 4) + "word" + "word" + "x" * 30_000
    assert _starts(r"word$", line) == []
    assert _starts(r"wordword\b", line) == []
    after_a_cut = "x" * (CUT - OVERLAP_CHARS) + "word" + "x" * 30_000
    assert _starts(r"^word", after_a_cut) == [] and _starts(r"\bword", after_a_cut) == []
    assert len(_starts(r"end$", line + "end")) == 1


@pytest.mark.parametrize(
    "query",
    ["(a(?1)?b?)+c", "(?R)?a", "(a(?-1)?)", "(?+1)(a)", "(?P<n>a(?&n)?)", "(?P<n>a(?P>n)?)", "(?x)(?P<n>a(?P >n)?)"],
)
def test_patterns_that_call_themselves_are_refused(query: str) -> None:
    with pytest.raises(TextProblem, match="call themselves"):
        Search(query, pattern=True)


def test_ordinary_groups_are_searched_and_too_many_are_not() -> None:
    line = "Total: 42 (?1)"
    for query in (
        r"(?i:total): (?P<sum>\d+)",
        r"(?-i:Total)",
        r"\(\?1\)",
        r"(?:t|T)otal(?=:)",
        r"(\d)(?P<n>\d) .(?!x)",
    ):
        assert len(_starts(query, line)) == 1, query
    assert len(_starts("(?1)", line, pattern=False)) == 1  # not a pattern: words
    with pytest.raises(TextProblem, match="over 20 groups"):
        Search("(a)" * 21, pattern=True)
