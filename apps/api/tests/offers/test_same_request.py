"""When two messages ask for the same thing (ADR 0065): the same words in the same order, however they were typed that
morning. Another number, date, name, address or link is another request, and so is another order."""

import time
from collections.abc import Callable

import pytest

from src.runtime.same_request import MOST_CHARACTERS, asks_for, mostly_in, same_request, stands_alone

EMAILS = "Summarise yesterday's new emails"

SAME = {
    "word for word": (EMAILS, EMAILS),
    "capitals and signs": (EMAILS, "summarise yesterdays new emails!!"),
    "a curly apostrophe": (EMAILS, "Summarise yesterday\u2019s new emails."),
    "please, and a greeting": (EMAILS, "Hi! Please summarise yesterday's new emails, thanks"),
    "can you … again": (EMAILS, "Can you summarise yesterday's new emails again?"),
    "good morning": (EMAILS, "Good morning, summarise yesterday's new emails"),
    "the bot by its name": (EMAILS, "Nova, summarise yesterday's new emails"),
    "the bot by its handle": (EMAILS, "@nova summarise yesterday's new emails"),
    "an article": ("Summarise the new emails from Sara", "summarise new emails from Sara"),
    "two letters swapped": (EMAILS, "Summarise yesterday's new emials"),
    "a letter left out": (EMAILS, "Sumarise yesteday's new emails"),
    "a letter too many": (EMAILS, "Summarrise yesterday's new emails"),
    "the key beside it": (EMAILS, "Summarise yesterfay's new emails"),
    "British and American": (EMAILS, "Summarize yesterday's new emails"),
    "American, and mistyped": (EMAILS, "Sumarize yesterday's new emails"),
    "one of them or more": ("Check the new lead in HubSpot", "Check the new leads in HubSpot"),
    "from typed as form": ("List what came in from customers", "List what came in form customers"),
    "e-mail and email": ("Read my new e-mails first", "Read my new emails first"),
    "the same number": ("Send me the top 5 leads", "please send me the top 5 leads"),
    "the same name": ("Send Sara the open invoices", "send Sara the open invoice"),
    "emoji": (EMAILS, "Summarise yesterday's new emails \U0001f64f"),
    "German": ("Fasse bitte die neuen Mails von gestern zusammen", "fasse die neuen mails von gestern zusammen, danke"),
    "German, mistyped": ("Prüfe die offenen Rechnungen und erinnere", "Prüfe die offnen Rechnungen und erinnere"),
    "Urdu": ("کل کی نئی ای میلز کا خلاصہ بنائیں", "براہ مہربانی کل کی نئی ای میلز کا خلاصہ بنائیں\u06d4"),
    "Urdu typed on an Arabic keyboard": ("کل کی نئی ای میلز کا خلاصہ", "كل كي نئي اي ميلز كا خلاصه"),
    "Urdu in Latin letters": ("kal ki nayi emails ka khulasa", "salam, kal ki nayi emails ka khulasa please"),
    "Spanish": ("Resume los correos nuevos de ayer", "Hola, resume los correos nuevos de ayer por favor"),
    "Japanese": ("昨日の新しいメールを要約して", "昨日の新しいメールを要約して。"),
    "Eastern digits": ("مجھے 5 نئے آرڈر دکھائیں", "مجھے \u06f5 نئے آرڈر دکھائیں"),
}

ANOTHER = {
    "another number": ("Where is order 4711 now", "Where is order 4712 now"),
    "another amount": ("List deals above 10,000 dollars", "List deals above 100,000 dollars"),
    "another time": ("Move the call to 9:00 please", "Move the call to 9:30 please"),
    "more than, less than": ("Show deals with value > 100", "Show deals with value < 100"),
    "another day": ("Summarise the emails from Monday", "Summarise the emails from Sunday"),
    "another day that looks alike": ("What is due on tuesday", "What is due on thursday"),
    "today and yesterday": ("Summarise today's new emails", EMAILS),
    "another date": ("Prepare the notes for 12 December", "Prepare the notes for 13 December"),
    "another month": ("Send the june report to finance", "Send the july report to finance"),
    "another name": ("Send Sara the open invoices", "Send Sana the open invoices"),
    "a name that looks alike": ("Email Marina the numbers", "Email Martina the numbers"),
    "one in small letters": ("email martin the new numbers", "email marvin the new numbers"),
    "a name in another form": ("write to simon about it", "write to simone about it"),
    "another address": ("Forward it to ali@acme.dev today", "Forward it to alia@acme.dev today"),
    "another link": ("Check https://acme.dev/a for errors", "Check https://acme.dev/b for errors"),
    "another file": ("Update report.xlsx with new sales", "Update reports.xlsx with new sales"),
    "the other way round": ("Translate this from German to English", "Translate this from English to German"),
    "the other way round, small": ("compare sales with costs", "compare costs with sales"),
    "whose is whose": ("Send Sara Ali's report", "Send Ali Sara's report"),
    "the end said first": (EMAILS, "Yesterday's new emails, please summarise"),
    "a not that moved": (
        "Pay the open invoices, don't remind the customers",
        "Don't pay the open invoices, remind the customers",
    ),
    "a not that moved, German": ("Prüfe die Mails, nicht die Termine", "Prüfe nicht die Mails, die Termine"),
    "a not": ("Do send the open invoices", "Don't send the open invoices"),
    "a not that looks like a slip": ("Zeig mir kleine Rechnungen von heute", "Zeig mir keine Rechnungen von heute"),
    "not and nothing": ("Sag dem Team nicht Bescheid", "Sag dem Team nichts Bescheid"),
    "a not, mistyped": ("Send Sara without the invoices", "Send Sara withou the invoices"),
    "a number in words": ("Show me three new leads", "Show me there new leads"),
    "a number in words, mistyped": ("Show me eighteen new leads", "Show me eigteen new leads"),
    "a number in German": ("Zeig mir sechzehn neue Leads", "Zeig mir sechzhen neue Leads"),
    "a name, mistyped": ("Send Fernando the open invoices", "send Fernado the open invoices"),
    "a name, small and mistyped": ("ask our friend Fernando for news", "ask our friend fernado for news"),
    "a not at the end": ("Send the invoices that are paid", "Send the invoices that are not paid"),
    "paid and unpaid": ("List all the paid invoices", "List all the unpaid invoices"),
    "a letter that makes a name of it": ("Tell karin the new plan", "Tell karina the new plan"),
    "words that look alike": ("List the new contacts for me", "List the new contracts for me"),
    "in and out": ("Include the drafts in it", "Exclude the drafts in it"),
    "a word more": (EMAILS, "Summarise yesterday's new emails from customers"),
    "something else": (EMAILS, "Summarise yesterday's new orders"),
    "hi to whom": ("Say hi to the whole team", "Say thanks to the whole team"),
    "a German name word": ("Prüfe die neuen Kunden heute", "Prüfe die neuen Kanden heute"),
    "Urdu": ("کل کی نئی ای میلز کا خلاصہ بنائیں", "آج کی نئی ای میلز کا خلاصہ بنائیں"),
    "Japanese": ("昨日の新しいメールを要約して", "今日の新しいメールを要約して"),
    "nothing said": ("please", "please"),
}


@pytest.mark.parametrize(("one", "other"), SAME.values(), ids=SAME.keys())
def test_the_same_request(one: str, other: str) -> None:
    called = ("Nova", "nova")
    assert same_request(one, other, called=called)
    assert same_request(other, one, called=called)


@pytest.mark.parametrize(("one", "other"), ANOTHER.values(), ids=ANOTHER.keys())
def test_another_request(one: str, other: str) -> None:
    assert not same_request(one, other)
    assert not same_request(other, one)


@pytest.mark.parametrize(
    "text",
    [
        EMAILS,
        "What's on my calendar this week",
        "Where is order 4711 now",
        "Prepare me for Monday's team meeting",
        "Send Sara the numbers at 9:30",
        "Is the shop up? We promised 24/7",
        "You may sum up the new orders",
        "کل کی نئی ای میلز کا خلاصہ بنائیں",
        "昨日の新しいメールを要約して",
    ],
)
def test_it_says_all_it_needs(text: str) -> None:
    assert stands_alone(text)


@pytest.mark.parametrize(
    "text",
    [
        "Yes, go ahead",
        "please do that again",  # two words, once the polite ones are gone
        "Do the same as yesterday with new emails",
        "Sum up the emails like last time",
        "Fasse die Mails wieder zusammen wie immer",
        "Prepare the notes for 12 December",
        "Prepare the notes for December 12th",
        "Prepare the notes for the 12th",
        "What came in on 2026-12-12 from customers",
        "What came in on 12/12 from customers",
        "Was kam am 12.12. von Kunden rein",
        "Bereite alles für den 3. März vor",
        "Show me the bookings for 5 may",
        "Send out the December report today",
        "\u06f1\u06f2 دسمبر کی رپورٹ مجھے بھیجیں",
        "/research what our competitors did today",
        "x " * 201,
        "",
    ],
)
def test_it_needs_something_that_isnt_in_it_or_passes(text: str) -> None:
    assert not stands_alone(text)


def least_time(work: Callable[[], object]) -> float:
    """In seconds, of the computing alone: the best of a few times, for a computer that does other things too."""
    took = []
    for _ in range(5):
        began = time.perf_counter()
        work()
        took.append(time.perf_counter() - began)
    return min(took)


def test_three_hundred_messages_take_no_time() -> None:
    """It runs on the server's one thread, where all runs wait for it. The longest that count, all alike at first."""
    start = " ".join(["Summarise what customers wrote about our überall products"] * 6)
    this = f"{start} today"
    assert 300 < len(this) <= MOST_CHARACTERS
    others = [f"{start} number{chr(97 + n % 26)}{chr(97 + n // 26)}" for n in range(300)]
    pasted = ["A long text somebody pasted. " * 4000] * 300

    def compare() -> list[str]:
        same = asks_for(this)
        return [text for text in (*others, *pasted) if same(text)]

    assert compare() == []
    assert least_time(compare) < 0.05


def test_it_never_reads_a_long_text() -> None:
    """Not even one that asks for the same."""
    long = f"{EMAILS} {'please ' * 80}"
    assert len(long) > MOST_CHARACTERS
    assert not same_request(EMAILS, long)


def test_a_long_routine_is_read_in_no_time() -> None:
    letters = "abcdefghijklmnopqrstuvwxyz"
    routine = " ".join(f"{letters[n % 26]}ord{letters[n // 26 % 26]} überall" for n in range(1500))
    request = " ".join(f"{letters[n % 26]}ort{letters[n % 7]} here" for n in range(40))
    assert not mostly_in(request, routine)
    assert least_time(lambda: mostly_in(request, routine)) < 0.05


def test_the_bots_name_is_no_word_of_the_request() -> None:
    assert stands_alone("Nova check the inbox")
    assert not stands_alone("Nova check the inbox", called=("Nova",))


def test_it_is_in_the_instructions_of_a_routine_by_hand() -> None:
    routine = "Every morning: summarise all new emails from yesterday, and put the urgent ones first."
    assert mostly_in(EMAILS, routine)
    assert not mostly_in("Check the open invoices and remind customers", routine)
    assert not mostly_in("please", routine)
