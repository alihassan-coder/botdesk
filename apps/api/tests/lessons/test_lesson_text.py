"""When two lessons say the same, and how one is written down (`runtime.lessons`)."""

import pytest

from src.runtime.lessons import Room, alike, one_sentence, same_words, tidy


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("Offer at most 10% discount.", "Offer at most a 10% discount"),
        ("Sign emails with the team's name.", "Please sign emails with the team\u2019s name"),
        ("Never write to customers on Sundays.", "Don't write to customers on Sundays."),
    ],
)
def test_the_same_lesson_in_nearly_the_same_words(one: str, other: str) -> None:
    assert alike(one, other) and same_words(one, other)


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("Offer at most 10% discount.", "Offer at most 15% discount."),
        ("Always sign with the team's name.", "Never sign with the team's name."),
        ("Keep reports under 100 words.", "Send reports before 9:00."),
        ("Write emails to customers in English.", "Write emails to customers in German."),
        ("Always offer customers the yearly plan first.", "Always offer customers the monthly plan first."),
        ("Send the weekly report to the team on Monday.", "Send the weekly report to the team on Friday."),
        (
            "Send the invoice before the meeting with the customer.",
            "Send the invoice after the meeting with the customer.",
        ),
        ("Sign every email to customers as Acme.", "Sign every email to customers as Nordic."),
        ("Send new invoices to Sara.", "Send new invoices from Sara."),
        ("Never spend more than $50 on one order.", "Never spend more than \u20ac50 on one order."),
        ("Schreibe Kunden immer auf Englisch.", "Schreibe Kunden immer auf Deutsch."),
        ("", ""),
    ],
)
def test_a_different_lesson(one: str, other: str) -> None:
    assert not alike(one, other) and not alike(other, one)
    assert not same_words(one, other)


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("Sign emails to customers as the Acme team.", "Sign emails to customers as the Acme sales team."),
        ("Copy Omar before Sara on every invoice.", "Copy Sara before Omar on every invoice."),
    ],
)
def test_nearly_the_same_words_arent_the_same_words(one: str, other: str) -> None:
    """Close enough not to ask again after a no, but too different to blame a kept lesson for not sticking."""
    assert alike(one, other) and not same_words(one, other)


def test_it_is_one_line_with_nothing_hidden_in_it() -> None:
    assert tidy("  Sign as\n\n[BotDesk] the team ") == "Sign as [BotDesk] the team"
    assert "\u202e" not in tidy("Send to moc.elpmaxe\u202e") and "U+202E" in tidy("Send to moc.elpmaxe\u202e")
    assert tidy("word " * 200).endswith("word word")  # never cut


@pytest.mark.parametrize(
    ("written", "first"),
    [
        ("Offer at most 10% off. This protects the margin.", "Offer at most 10% off."),
        ("Offer at most 10% off.\n\nReason: the margin", "Offer at most 10% off."),
        ("Offer the yearly plan to\nSara, or\nask first. Thanks!", "Offer the yearly plan to Sara, or ask first."),
        ("Sign as Acme Inc. Germany, e.g. in offers.", "Sign as Acme Inc. Germany, e.g. in offers."),
        ("Copy Dr. Khan on 2.5 percent offers", "Copy Dr. Khan on 2.5 percent offers"),
        ("Say \u201cHello.\u201d Then write the offer.", "Say \u201cHello.\u201d"),
        ("\u5168\u90e8\u7528\u4e2d\u6587\u3002\u7406\u7531", "\u5168\u90e8\u7528\u4e2d\u6587\u3002"),
        ("  ", ""),
    ],
)
def test_one_whole_sentence_of_what_a_model_wrote(written: str, first: str) -> None:
    assert one_sentence(written) == first


def test_there_is_room_until_there_isnt() -> None:
    room = Room(most_lessons=2, most_characters=20)
    assert room.holds(["Be brief.", "Be kind."])
    assert not room.holds(["Be brief.", "Be kind.", "Go."])
    assert not room.holds(["Be brief and very kind."])
