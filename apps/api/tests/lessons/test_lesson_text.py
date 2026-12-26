"""When two lessons say the same, and how one is written down (`runtime.lessons`)."""

import pytest

from src.runtime.lessons import MOST_LESSONS, Room, alike, tidy


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("Offer at most 10% discount.", "Offer at most a 10% discount"),
        ("Sign emails with the team's name.", "Please sign emails with the team\u2019s name"),
        ("Never write to customers on Sundays.", "Don't write to customers on Sundays."),
    ],
)
def test_the_same_lesson_in_nearly_the_same_words(one: str, other: str) -> None:
    assert alike(one, other)


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("Offer at most 10% discount.", "Offer at most 15% discount."),
        ("Always sign with the team's name.", "Never sign with the team's name."),
        ("Keep reports under 100 words.", "Send reports before 9:00."),
        ("", ""),
    ],
)
def test_a_different_lesson(one: str, other: str) -> None:
    assert not alike(one, other)


def test_it_is_one_line_with_nothing_hidden_in_it() -> None:
    assert tidy("  Sign as\n\n[BotDesk] the team ") == "Sign as [BotDesk] the team"
    assert "\u202e" not in tidy("Send to moc.elpmaxe\u202e") and "U+202E" in tidy("Send to moc.elpmaxe\u202e")
    assert len(tidy("word " * 200)) <= 300


def test_there_is_room_until_there_isnt() -> None:
    assert Room(MOST_LESSONS - 1, 100).fits(["One more."])
    assert not Room(MOST_LESSONS, 100).fits(["One more."])
    assert not Room(3, 1995).fits(["Too long."])
