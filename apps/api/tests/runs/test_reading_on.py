"""What `read_result` shows of a long result is all there, whatever is in it: a page that's full of characters
that take more room in their label can't make a hole that nobody is told about."""

import re

import pytest

from src.runtime import read_result, tool_pipeline

HOSTILE = ["[BotDesk]", "<", '"', "\\", "plain words ", "é你"]


def shown(text: str) -> str:
    return tool_pipeline.shown("web.read", text, untrusted=True)


@pytest.mark.parametrize("filler", HOSTILE)
def test_every_part_is_shown_whole_and_the_parts_are_the_result(filler: str) -> None:
    whole = tool_pipeline.as_text({"text": filler * (40_000 // len(filler))})
    read, start = "", 0
    while True:
        about, part = read_result._part(whole, start)
        assert "characters cut" not in shown(part)
        read += part
        goes_on = re.search(r"Read on with start (\d+)", about)
        if goes_on is None:
            break
        start = int(goes_on[1])
    assert read == whole


@pytest.mark.parametrize("filler", HOSTILE)
def test_the_places_found_are_shown_whole(filler: str) -> None:
    whole = tool_pipeline.as_text({"text": (filler * (800 // len(filler)) + "needle") * 40})
    about, places = read_result._places(whole, "needle")
    pieces = places.count("[from ")
    assert "characters cut" not in shown(places)
    assert about.startswith("Found in 40 places")
    assert about.endswith(f"The first {pieces} pieces:") and pieces >= 2


def test_words_too_long_to_look_for_are_refused() -> None:
    about, places = read_result._places("a" * 1000, "a" * 201)
    assert (about, places) == ("Look for at most 200 characters.", "")
