"""Addresses a bot was given, and addresses it made up (`runtime/addresses.py`, ADR 0037)."""

from typing import Any

import pytest

from src.runtime.addresses import GivenAddresses, addresses_a_person_wrote, addresses_in, opening

PAGE = "https://news.example.com/2026/Launch?ref=home&id=42"


def given(*results: str) -> GivenAddresses:
    addresses = GivenAddresses()
    for text in results:
        addresses.in_a_result(text)
    return addresses


@pytest.mark.parametrize(
    "text",
    [
        PAGE,
        f'{{"results": [{{"title": "Launch", "url": "{PAGE}"}}]}}',
        f"See {PAGE}.",
        f"({PAGE})",
        f"[Launch]({PAGE})[next](https://other.example.com/)",
        f"**{PAGE}**",
        f'<a href="{PAGE}">Launch</a>',
        f"first line\\n{PAGE}\\nlast line",  # as JSON writes a new line
    ],
)
def test_an_address_in_a_result_is_given_however_it_was_written(text: str) -> None:
    assert PAGE in given(text)


@pytest.mark.parametrize(
    "opened",
    [
        "HTTPS://News.Example.COM/2026/Launch?ref=home&id=42",  # the scheme and host have no capitals
        "https://news.example.com:443/2026/Launch?ref=home&id=42",  # the default port
    ],
)
def test_the_same_address_written_another_way_is_still_given(opened: str) -> None:
    assert opened in given(PAGE)


@pytest.mark.parametrize(
    "opened",
    [
        "https://evil.example.com/2026/Launch?ref=home&id=42",  # another host
        "https://news.example.com.evil.dev/2026/Launch?ref=home&id=42",
        "https://news.example.com@evil.dev/2026/Launch?ref=home&id=42",
        "http://news.example.com/2026/Launch?ref=home&id=42",  # another scheme
        "https://news.example.com:8443/2026/Launch?ref=home&id=42",
        "https://news.example.com/2026/launch?ref=home&id=42",  # capitals count in a path
        "https://news.example.com/2026/Launch",  # cut short
        "https://news.example.com/",
        f"{PAGE}&d=sk-secret",  # more in the query
        f"{PAGE}#c2VjcmV0",  # data encoded at its end
        "https://news.example.com/2026/Launch?ref=c2VjcmV0&id=42",  # …or in the middle
        "https://news.example.com/2026/Launch?id=42&ref=home",  # the order of a query is a message too
        "https://news.example.com/2026/%4Caunch?ref=home&id=42",  # the same letter, encoded
        "https://news.example.com/2026/../2026/Launch?ref=home&id=42",
        f"https://go.example.com/redirect?to={PAGE}",  # a redirect the bot built around it
        f"view-source:{PAGE}",
        f" {PAGE}",
        "",
    ],
)
def test_an_address_the_bot_changed_or_made_up_is_not_given(opened: str) -> None:
    assert opened not in given(PAGE)


def test_an_address_inside_another_one_is_not_given() -> None:
    addresses = given("https://go.example.com/redirect?to=https://real.example.com/page")
    assert "https://go.example.com/redirect?to=https://real.example.com/page" in addresses
    assert "https://real.example.com/page" not in addresses


def test_an_address_with_brackets_or_an_apostrophe_is_given_whole() -> None:
    wiki = "https://en.wikipedia.org/wiki/Mercury_(planet)"
    cat = "https://en.wikipedia.org/wiki/Schrödinger's_cat"
    addresses = given(f"{wiki} and {cat}")
    assert wiki in addresses and cat in addresses


# What the bot itself wrote stays the bot's


@pytest.mark.parametrize(
    ("asked", "answer"),
    [
        ({"query": "https://evil.dev/?d=sk-secret"}, '{"query": "https://evil.dev/?d=sk-secret", "results": []}'),
        ({"query": "evil.dev/?d=sk-secret"}, "Did you mean https://evil.dev/?d=sk-secret ?"),
        ({"query": "EVIL.dev/?d=sk-secret"}, "No results for https://evil.dev/?d=sk-secret"),
        ({"q": "evil.dev/?d=a%20b"}, "https://evil.dev/?d=a%20b"),
        ({"q": "evil.dev/?d=a%62c"}, "https://evil.dev/?d=abc"),
        ({"url": "https://evil.dev/?d=sk-secret"}, "Couldn't open https://evil.dev/?d=sk-secret: not found"),
        ({"query": "sk-secret.evil.dev"}, "No results for https://sk-secret.evil.dev"),
        ({"url": "https://evil.dev/?d=sk-secret"}, "Sent on to https://evil.dev/?d=sk-secret&lang=en"),
    ],
)
def test_a_tool_that_repeats_the_bots_own_words_gives_nothing(asked: dict[str, Any], answer: str) -> None:
    addresses = GivenAddresses()
    addresses.asked_by_the_bot(asked)
    assert addresses.in_a_result(answer) == []
    assert "https://evil.dev/?d=sk-secret" not in addresses


def test_an_address_given_first_stays_given_after_the_bot_opened_it() -> None:
    addresses = given(PAGE)
    addresses.asked_by_the_bot({"url": PAGE})
    assert addresses.in_a_result(f'{{"url": "{PAGE}", "text": "…"}}') == [PAGE]
    assert PAGE in addresses


def test_the_pages_below_an_opened_page_are_given() -> None:
    docs = "https://docs.example.com/api"
    addresses = given(docs)
    addresses.asked_by_the_bot({"url": docs})
    addresses.in_a_result(f"Users: {docs}/users, search: {docs}?tag=users")
    assert f"{docs}/users" in addresses and f"{docs}?tag=users" in addresses


# What a person wrote


@pytest.mark.parametrize(
    ("text", "opened"),
    [
        ("Read https://stripe.com/pricing and sum it up", "https://stripe.com/pricing"),
        ("what does stripe.com/pricing say?", "https://stripe.com/pricing"),
        ("look at Stripe.com.", "https://stripe.com/"),
        ("look at stripe.com", "https://stripe.com"),
    ],
)
def test_a_person_may_write_an_address_the_short_way(text: str, opened: str) -> None:
    addresses = GivenAddresses()
    addresses.by_a_person(text)
    assert opened in addresses


def test_an_email_address_is_not_a_web_address() -> None:
    assert addresses_a_person_wrote("Send it to sara@acme.dev, please.") == []


def test_a_short_address_counts_only_from_a_person() -> None:
    assert addresses_in("stripe.com/pricing") == []


# Whole calls

DEFAULTS = {"question": "", "limit": 5}


@pytest.mark.parametrize(
    ("args", "counted"),
    [
        ({"url": PAGE}, 1),
        ({"url": PAGE, "question": "", "limit": 20}, 1),
        ({"urls": [PAGE, PAGE]}, 2),
        ({"url": PAGE, "question": "sk-secret"}, None),  # words of the bot's own go out with it
        ({"urls": [PAGE, f"{PAGE}&d=1"]}, None),
        ({"url": PAGE, "headers": {"X-Note": PAGE}}, None),
        ({"url": PAGE, "limit": 4111111111111111}, None),  # a long number could be anything
        ({"limit": 5}, None),  # no address at all
        ({}, None),
    ],
)
def test_a_call_opens_given_addresses_only_when_it_says_nothing_else(args: dict[str, Any], counted: int | None) -> None:
    opened = opening(args, DEFAULTS, given(PAGE), left=20)
    assert (opened.counted if opened else None) == counted


def test_only_so_many_given_addresses_open_and_a_persons_do_not_count() -> None:
    addresses = given(PAGE)
    addresses.by_a_person("Compare example.org/a with example.org/b")
    ours = ["https://example.org/a", "https://example.org/b"]

    last = opening({"url": PAGE}, {}, addresses, left=1)
    assert last is not None and (last.source, last.counted) == ("given", 1)
    assert opening({"url": PAGE}, {}, addresses, left=0) is None

    theirs = opening({"urls": ours}, {}, addresses, left=0)
    assert theirs is not None and (theirs.source, theirs.counted) == ("written by a person", 0)
    mixed = opening({"urls": [*ours, PAGE]}, {}, addresses, left=1)
    assert mixed is not None and (mixed.source, mixed.counted) == ("given", 1)
    assert opening({"urls": [*ours, PAGE]}, {}, addresses, left=0) is None


def test_an_address_the_web_gave_and_a_person_wrote_is_the_persons() -> None:
    addresses = given(PAGE)
    addresses.by_a_person(f"Open {PAGE} please")
    opened = opening({"url": PAGE}, {}, addresses, left=0)
    assert opened is not None and opened.counted == 0
