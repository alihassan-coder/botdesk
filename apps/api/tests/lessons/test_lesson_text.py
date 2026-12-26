"""When two lessons say the same, and how one is written down (`runtime.lessons`)."""

import pytest

from src.runtime.lessons import Room, alike, one_sentence, rival_of, same_words, tidy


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


KEPT = [
    "Be brief.",
    "Write emails to customers in English.",
    "Offer at most 10% discount.",
    "Answer in German.",
    "请用英文给客户写邮件",
]


@pytest.mark.parametrize(
    ("text", "rival"),
    [
        ("Write emails to customers in German.", 1),
        ("Always write customer emails in German.", 1),
        ("Never offer more than 10% discount.", 2),
        ("Keep discounts at 10 percent or less.", 2),
        ("Don't give customers a discount above 10%.", 2),
        ("Never offer more than 15% discount.", 2),
        ("Never offer a discount.", 2),
        ("Answer in English.", 3),
        ("请用德文给客户写邮件", 4),
        ("Be kind.", None),
        ("Write emails in a friendly tone.", None),
        ("Keep reports under 100 words.", None),
        ("Send invoices to customers before 9:00.", None),
        ("", None),
    ],
)
def test_which_kept_lesson_a_new_one_speaks_of_too(text: str, rival: int | None) -> None:
    assert rival_of(text, KEPT) == rival


def test_it_is_one_line_with_nothing_hidden_in_it() -> None:
    assert tidy("  Sign as\n\n[BotDesk] the team ") == "Sign as [BotDesk] the team"
    assert "\u202e" not in tidy("Send to moc.elpmaxe\u202e") and "U+202E" in tidy("Send to moc.elpmaxe\u202e")
    assert tidy("word " * 200).endswith("word word")  # never cut


@pytest.mark.parametrize(
    ("written", "first"),
    [
        ("Offer at most 10% discount. This protects the margin.", "Offer at most 10% discount."),
        ("Offer at most 10%. Never more.", "Offer at most 10%."),
        ("Ask me before sending! It matters.", "Ask me before sending!"),
        ("Offer at most 10% off.\n\nReason: the margin", "Offer at most 10% off."),
        ("Offer the yearly plan to\nSara, or\nask first. Thanks!", "Offer the yearly plan to Sara, or ask first."),
        ("Sign as Acme Inc. Germany, e.g. in offers.", "Sign as Acme Inc. Germany, e.g. in offers."),
        ("Copy Dr. Khan on 2.5 percent offers", "Copy Dr. Khan on 2.5 percent offers"),
        ("  ", ""),
    ],
)
def test_one_whole_sentence_of_what_a_model_wrote(written: str, first: str) -> None:
    assert one_sentence(written) == first


@pytest.mark.parametrize(
    "written",
    [
        "Always quote prices excl. VAT.",
        "Quote prices excl. VAT for customers in Germany. They ask for it.",
        "Send it approx. Monday, and in Sept. Fridays.",
        "Nenne Preise zuzügl. Versand und einschl. Verpackung.",
        "Melde dich bis zum 3. Oktober.",
        "Address them as Messrs. Khan and Co. Always.",
        "Use Yahoo! Mail for newsletters.",
        "Say “Hello.” Then write the offer.",
        "「ありがとう。」と書く。必ず。",
        "Follow this order:\n\n1. Greeting\n2. Offer",
        "Understood. Offer at most 10%",
    ],
)
def test_where_it_isnt_sure_that_a_sentence_ends_all_of_it_is_kept(written: str) -> None:
    assert one_sentence(written) == " ".join(written.split())


def test_there_is_room_until_there_isnt() -> None:
    room = Room(most_lessons=2, most_characters=20)
    assert room.holds(["Be brief.", "Be kind."])
    assert not room.holds(["Be brief.", "Be kind.", "Go."])
    assert not room.holds(["Be brief and very kind."])
