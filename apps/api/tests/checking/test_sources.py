"""Are the reply's sources real? (ADR 0041 §1.) Tables of replies against what the run read: forgiving
about how things are written, strict about anything that was made up."""

from typing import Any

import pytest

from src.runtime.checking.sources import SourceCheck, ToolRecord, check_sources

PAGE = "https://acme.dev/pricing"


def opened(url: str = PAGE, text: str = "") -> ToolRecord:
    return ToolRecord("web.read", "read", {"url": url}, {"url": url, "text": text})


def searched(*urls: str) -> ToolRecord:
    results = [{"title": "A page", "url": url, "snippet": "About it"} for url in urls]
    return ToolRecord("web.search", "read", {"query": "acme pricing"}, {"results": results})


def states(check: SourceCheck) -> list[str]:
    return [link.state for link in check.links]


# Links


@pytest.mark.parametrize(
    "written",
    [
        "https://acme.dev/pricing",
        "https://acme.dev/pricing/",
        "http://www.acme.dev/pricing",
        "HTTPS://ACME.dev/pricing#team",
        "https://acme.dev:443/pricing",
        "https://acme.dev/pricing?utm_source=chat&utm_medium=bot",
        "https://acme.dev/%70ricing",
    ],
)
@pytest.mark.parametrize("around", ["See {}.", "([the prices]({}))", "<{}>", "**{}**", "| Acme | {} |", "({})"])
def test_a_link_is_the_page_that_was_opened_however_its_written(written: str, around: str) -> None:
    assert states(check_sources(around.format(written), [opened()])) == ["opened"]


@pytest.mark.parametrize(
    ("reply", "records", "given", "expected"),
    [
        ("See https://acme.dev/pricing", [searched(PAGE)], "", ["returned"]),
        ("See https://acme.dev/pricing", [], "Read https://acme.dev/pricing please", ["given"]),
        ("See https://acme.dev/prices", [opened()], "", ["not_seen"]),
        ("See https://acme.dev/pricing?plan=team", [opened()], "", ["not_seen"]),
        ("See https://acme.dev/Pricing", [opened()], "", ["not_seen"]),
        ("See https://acme.dev", [opened()], "", ["returned"]),  # the front page of a site it read
        ("See https://evil-acme.dev", [opened()], "", ["not_seen"]),
        ("Nothing was read: https://acme.dev/pricing", [], "", ["not_seen"]),
        ("No links here.", [opened()], "", []),
        ("Twice: https://acme.dev/pricing and https://acme.dev/pricing/", [opened()], "", ["opened"]),
        ("[a](https://acme.dev/pricing) [b](https://made-up.dev/x)", [opened()], "", ["opened", "not_seen"]),
    ],
)
def test_where_a_link_came_from(reply: str, records: list[ToolRecord], given: str, expected: list[str]) -> None:
    assert states(check_sources(reply, records, given=given)) == expected


def test_a_link_with_brackets_of_its_own_keeps_them() -> None:
    url = "https://en.wikipedia.org/wiki/Lahore_(disambiguation)"
    for reply in (f"See {url}.", f"(see {url})", f"[Lahore]({url})"):
        assert states(check_sources(reply, [opened(url)])) == ["opened"], reply


def test_links_in_code_arent_sources() -> None:
    reply = "Run `curl https://api.acme.dev/v1` or:\n```sh\ncurl https://api.acme.dev/v2\n```\nThen see https://x.dev/y"
    assert [link.url for link in check_sources(reply, []).links] == ["https://x.dev/y"]


def test_the_page_a_redirect_landed_on_counts_as_opened() -> None:
    record = ToolRecord("web.read", "read", {"url": "https://acme.dev/go"}, {"finalUrl": PAGE, "text": ""})
    assert states(check_sources(f"See {PAGE} or https://acme.dev/go", [record])) == ["opened", "opened"]


def test_a_link_the_bot_wrote_in_an_email_isnt_a_page_it_opened() -> None:
    sent = ToolRecord("gmail.send", "external-send", {"body": "See https://made-up.dev/x"}, {"sent": True})
    assert states(check_sources("I sent them https://made-up.dev/x", [sent])) == ["not_seen"]


# Passages


@pytest.mark.parametrize(
    ("reply", "found"),
    [
        ("The page says “Refunds are issued within 14 days of purchase”.", True),
        ('It states "refunds   are issued within 14 DAYS of purchase."', True),
        ("It says “Refunds are issued … of purchase”.", True),
        ("It says “Refunds [...] within 14 days of purchase”.", True),
        ("It says “[All] refunds are issued within 14 days”.", True),
        ("According to them:\n\n> Refunds are issued within **14 days**\n> of purchase.\n", True),
        ("> Refunds are issued within 14 days of purchase.\n\nhttps://acme.dev/pricing", True),
        ("The page says “Refunds are issued within 30 days of purchase”.", False),
        ("It says “of purchase … refunds are issued”.", False),  # the pieces are there, the other way round
        ("They said “We don't offer any refunds at all”.", False),
        ("According to them:\n\n> Refunds are never given to anyone.\n", False),
    ],
)
def test_a_quoted_passage_is_looked_for_in_what_was_read(reply: str, found: bool) -> None:
    page = opened(text="Acme's rules.\nRefunds are issued within 14 days\nof purchase. Ask finance for anything older.")
    claims = check_sources(reply, [page]).claims
    assert [(claim.kind, claim.found) for claim in claims if claim.kind == "quote"] == [("quote", found)]


@pytest.mark.parametrize(
    "reply",
    [
        "You could write: “Thanks for your patience, your refund is on its way.”",
        "The page says it's “best in class”.",  # too short to hold against a page
        "Here's a draft:\n\n> Hi Sara, thanks for getting in touch about the launch.\n",
        'Run `echo "it says hello to all of the world"`.',
    ],
)
def test_wording_that_isnt_quoted_from_anywhere_is_left_alone(reply: str) -> None:
    assert check_sources(reply, [opened(text="Something else.")]).claims == ()


def test_what_the_bot_wrote_somewhere_may_be_quoted_back_but_not_what_it_searched_for() -> None:
    reply = "The email says “Thursday at 3 PM works for all of us”."
    sent = ToolRecord("gmail.send", "external-send", {"body": "Thursday at 3 PM works for all of us."}, {"sent": True})
    search = ToolRecord("web.search", "read", {"query": "Thursday at 3 PM works for all of us"}, {"results": []})
    assert [claim.found for claim in check_sources(reply, [sent]).claims] == [True]
    assert [claim.found for claim in check_sources(reply, [search]).claims] == [False]


def test_the_persons_own_words_arent_an_invention() -> None:
    reply = "You said “we never ship on a Friday afternoon”."
    given = "Remember: we never ship on a Friday afternoon!"
    assert [claim.found for claim in check_sources(reply, [opened()], given=given).claims] == [True]


# Numbers next to a link


@pytest.mark.parametrize(
    ("said", "page", "found"),
    [
        ("$1,420.50", "Total 1,420.50 USD", True),
        ("$1,420.50", "Total: 1.420,50 €", True),
        ("$1,420.50", "Total 1 420,50", True),
        ("$1,420", "Total $1,240", False),
        ("$1,420", "Total $1,420.30", True),  # to the dollar
        ("$1,420", "Total $14,200", False),
        ("42%", "up 42 percent", True),
        ("42%", "up 41.7%", True),
        ("42%", "up 24%", False),
        ("3.14", "3.14159", True),
        ("3.15", "3.14159", False),
        ("1.2 million", "1,234,567 people", True),
        ("1.3 million", "1,234,567 people", False),
        ("$5M", "5 million dollars", True),
        ("$5M", "$5,000,000", True),
        ("$5M", "$6,000,000", False),
        ("2 bn", "2.04 billion", True),
        ("12k", "12,340 stars", True),
        ("about 1,400", "1,432 people", True),
        ("about 1,400", "1,622 people", False),
        ("1,400", "1,432 people", False),
        ("Rs 45,000", "PKR 45000", True),
        ("2026", "12/22/26", True),
        ("17", "Seventeen? No: 17 of them", True),
        ("180 staff", "We are 81 people", False),
    ],
)
@pytest.mark.parametrize("shape", ["It is {} ([source]({})).", "- It is {}. (Source: {})", "| Acme | {} | {} |"])
def test_a_number_next_to_a_link_is_looked_for_in_what_was_read(shape: str, said: str, page: str, found: bool) -> None:
    check = check_sources(shape.format(said, PAGE), [opened(text=page)])
    assert [(claim.kind, claim.found, claim.url) for claim in check.claims] == [("number", found, PAGE)]


@pytest.mark.parametrize(
    "reply",
    [
        "Revenue was $9 million last year.\n\nMore at https://acme.dev/pricing",  # not next to the link
        "Here are 3 options from https://acme.dev/pricing",
        "1. The plans: https://acme.dev/pricing",
        "See https://acme.dev/pricing-2019-v44",  # a number in the address itself
    ],
)
def test_numbers_that_need_no_source(reply: str) -> None:
    assert check_sources(reply, [opened(text="Nothing.")]).claims == ()


def test_this_year_needs_no_source() -> None:
    reply = "It changed in 2026 (https://acme.dev/pricing)"
    assert check_sources(reply, [opened(text="Nothing.")], this_year=2026).not_found == ()
    assert check_sources(reply, [opened(text="Nothing.")], this_year=2031).not_found != ()


def test_numbers_in_a_tools_data_count_as_much_as_in_its_text() -> None:
    record = ToolRecord("crm.deal", "read", {"id": 7}, {"url": PAGE, "deal": {"amount": 1420.5, "seats": [250]}})
    check = check_sources(f"The deal is $1,420.50 for 250 seats ({PAGE})", [record])
    assert [claim.found for claim in check.claims] == [True, True]


# Where BotDesk can't look


def test_a_local_agents_reading_is_never_called_invented() -> None:
    step: dict[str, Any] = {"title": f"Fetch {PAGE}"}
    record = ToolRecord("local.claude-code.fetch", "read", step, {"detail": "200 OK"})
    reply = f"It's $99 ({PAGE}), and “cheaper than all of the others” says https://other.dev/review"
    check = check_sources(reply, [record], sees_everything=False)
    assert states(check) == ["opened"]
    assert check.claims == ()


def test_a_reply_full_of_links_stays_a_short_list() -> None:
    reply = "\n".join(f"- {n * 100 + 13} at https://made-up.dev/{n}" for n in range(200))
    check = check_sources(reply, [opened(text="Nothing.")])
    assert len(check.links) == 20 and len(check.claims) == 20
