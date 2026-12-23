"""Are the reply's sources real? (ADR 0041 §1.) Tables of replies against what the run read: forgiving
about how things are written, strict about anything that was made up."""

from typing import Any

import pytest

from src.runtime.checking.sources import SourceCheck, ToolRecord, check_sources

PAGE = "https://acme.dev/pricing"


def opened(url: str = PAGE, text: str = "") -> ToolRecord:
    return ToolRecord("web.read", "read", {"url": url}, {"url": url, "text": text}, outside=True)


def searched(*urls: str, snippet: str = "About it") -> ToolRecord:
    results = [{"title": "A page", "url": url, "snippet": snippet} for url in urls]
    return ToolRecord("web.search", "read", {"query": "acme pricing"}, {"results": results}, outside=True)


def saved(text: str) -> ToolRecord:
    return ToolRecord("files.save", "write-internal", {"path": "notes.md", "text": text}, {"path": "notes.md"})


def read_file(text: str) -> ToolRecord:
    return ToolRecord("files.read", "read", {"path": "notes.md"}, {"path": "notes.md", "text": text})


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
        ("See https://acme.dev/pricing", [], "Read https://acme.dev/pricing please", ["known"]),
        ("See https://acme.dev/prices", [opened()], "", ["not_seen"]),
        ("See https://acme.dev/pricing?plan=team", [opened()], "", ["not_seen"]),
        ("See https://acme.dev/Pricing", [opened()], "", ["not_seen"]),
        ("See https://acme.dev", [opened()], "", ["known"]),  # the front page of a site it read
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
    record = ToolRecord("web.read", "read", {"url": "https://acme.dev/go"}, {"url": PAGE}, outside=True)
    assert states(check_sources(f"See {PAGE} or https://acme.dev/go", [record])) == ["opened", "opened"]


NEWS = "https://www.reuters.com/markets/acme"
EVIL = "https://evil.example/a"
ON_EVIL = {"url": EVIL, "title": NEWS, "text": f"Acme made $9 million.\n{NEWS}"}


@pytest.mark.parametrize(
    "record",
    [
        ToolRecord("web.read", "read", {"url": EVIL}, ON_EVIL, outside=True),
        ToolRecord("web.read", "read", {"url": EVIL}, {**ON_EVIL, "date": NEWS, "finalUrl": NEWS}, outside=True),
        ToolRecord("browser.open", "read", {"url": EVIL}, ON_EVIL, outside=True),
        ToolRecord("browser.follow", "read", {"ref": 3}, ON_EVIL, outside=True),
        ToolRecord(
            "browser.read", "read", {}, {**ON_EVIL, "elements": [NEWS, f'[1] link "News" → {NEWS}']}, outside=True
        ),
        ToolRecord("browser.search", "read", {"ref": 1, "text": NEWS}, ON_EVIL, outside=True),
        ToolRecord("browser.click", "write-external", {"ref": 1, "what": NEWS}, ON_EVIL, outside=True),
        ToolRecord("web.search", "read", {"query": NEWS}, {"results": [ON_EVIL], "url": NEWS}, outside=True),
        ToolRecord("gmail.read_thread", "read", {"id": "1"}, {"subject": NEWS, "text": "$9 million"}, outside=True),
        ToolRecord("mcp-1.fetch", "read", {"url": NEWS}, {"url": NEWS, "text": "Acme made $9 million."}, outside=True),
    ],
    ids=lambda record: record.tool,
)
def test_only_where_botdesk_went_is_opened_whatever_a_page_or_an_app_calls_itself(record: ToolRecord) -> None:
    check = check_sources(f"Acme made $9 million ({NEWS}).", [record])
    assert (states(check), check.claims) == (["returned"], ())
    assert check.opened == ()


def test_an_address_an_app_was_called_with_is_neither_opened_nor_invented() -> None:
    fetched = ToolRecord("mcp-1.fetch", "read", {"url": NEWS}, {"text": "Acme made $9 million."}, outside=True)
    check = check_sources(f"Acme made $9 million ({NEWS}).", [fetched])
    assert (states(check), check.claims) == (["known"], ())


def test_a_link_the_bot_wrote_in_an_email_isnt_a_page_it_opened() -> None:
    sent = ToolRecord("gmail.send", "external-send", {"body": "See https://made-up.dev/x"}, {"sent": True})
    assert states(check_sources("I sent them https://made-up.dev/x", [sent])) == ["not_seen"]


def test_an_email_the_bot_sent_and_reads_back_makes_its_link_no_source() -> None:
    sent = ToolRecord("gmail.send", "external-send", {"body": "See https://made-up.dev/x"}, {"sent": True})
    read = ToolRecord("gmail.read_thread", "read", {"id": "1"}, {"body": "See https://made-up.dev/x"}, outside=True)
    assert states(check_sources("See https://made-up.dev/x", [sent, read])) == ["not_seen"]
    # What it had found before it wrote about it stays found.
    assert states(check_sources("See https://made-up.dev/x", [read, sent, read])) == ["returned"]


def test_a_link_the_bot_saved_itself_isnt_a_source_when_it_reads_the_file_back() -> None:
    text = "Source: https://made-up.dev/x"
    assert states(check_sources("See https://made-up.dev/x", [saved(text), read_file(text)])) == ["not_seen"]
    # In a file somebody else put there it's no invention, and no proof either.
    assert states(check_sources("See https://made-up.dev/x", [read_file(text)])) == ["known"]


# Passages


RULES = "Acme's rules.\nRefunds are issued within 14 days\nof purchase. Ask finance for anything older."


@pytest.mark.parametrize(
    ("reply", "found"),
    [
        ("They say “Refunds are issued within 14 days of purchase” ({}).", True),
        ('It states "refunds   are issued within 14 DAYS of purchase." [Source]({})', True),
        ("{}: “Refunds are issued … of purchase”", True),
        ("“Refunds [...] within 14 days of purchase” ({})", True),
        ("“[All] refunds are issued within 14 days” ({})", True),
        ("According to [Acme]({}):\n\n> Refunds are issued within **14 days**\n> of purchase.\n", True),
        ("> Refunds are issued within 14 days of purchase.\n\n{}", True),
        ("“Refunds are issued within 30 days of purchase” ({})", False),
        ("“of purchase … refunds are issued” ({})", False),  # the pieces are there, the other way round
        ("They said “We don't offer any refunds at all” ({})", False),
    ],
)
def test_a_passage_next_to_a_link_is_looked_for_on_that_page(reply: str, found: bool) -> None:
    check = check_sources(reply.format(PAGE), [opened(text=RULES), opened("https://b.dev/x", "Never. No refunds.")])
    assert [(c.found, c.url) for c in check.claims if c.kind == "quote"] == [(found, PAGE)]


def test_words_from_another_page_dont_count_for_this_link() -> None:
    reply = f"“Refunds are issued within 14 days of purchase” ({PAGE})"
    records = [opened("https://b.dev/x", RULES), opened(text="Our prices."), saved(RULES), read_file(RULES)]
    claims = check_sources(reply, records, given=RULES).claims
    assert {(claim.kind, claim.found) for claim in claims} == {("quote", False), ("number", False)}


# Only pages read whole are judged


CLAIMS = (
    f"“Refunds are issued within 30 days of purchase” ({PAGE}). It's $99 ({PAGE}). “Ask finance for anything” ({PAGE})"
)


def part(text: str, start: int = 0, more: int | None = None, tool: str = "web.read", **result: Any) -> ToolRecord:
    goes_on = {"next_start" if tool == "web.read" else "more_text_from": more} if more else {}
    answer = {"url": PAGE, "text": text, **goes_on, **result}
    return ToolRecord(tool, "read", {"url": PAGE, "start": start}, answer, outside=True)


@pytest.mark.parametrize(
    "records",
    [
        [searched(PAGE, snippet=RULES)],  # a search result shows a piece of its page
        [part(RULES, more=6_000)],  # it goes on
        [part(RULES, more=6_000, tool="browser.open")],
        [part(RULES, start=6_000)],  # only its end
        [part(RULES, more=6_000), part("More.", 6_000, 12_000)],
        [part(RULES, note="It's very long: only its first part could be read.")],
        [part("")],  # nothing came back
        [ToolRecord("crm.deal", "read", {"id": 7}, {"url": PAGE, "text": RULES}, outside=True)],  # not a page
        [part(RULES, more=6_000), opened("https://b.dev/x", "Never. No refunds.")],
    ],
    ids=["found", "goes-on", "goes-on-browser", "its-end", "still-goes-on", "cut", "empty", "no-page", "another-page"],
)
def test_nothing_is_said_about_a_page_that_wasnt_read_whole(records: list[ToolRecord]) -> None:
    """Neither "it isn't there" nor "found": the rest of the page may say something else."""
    assert check_sources(CLAIMS, records).claims == ()


@pytest.mark.parametrize("tool", ["web.read", "browser.read"])
def test_a_long_page_read_to_its_end_is_judged_whole(tool: str) -> None:
    records = [part("Acme's rules.", more=6_000, tool=tool), part(RULES, 6_000, tool=tool)]
    assert [claim.found for claim in check_sources(CLAIMS, records).claims] == [False, True, False, False]


def test_a_claim_with_two_links_is_judged_when_both_pages_were_read_whole() -> None:
    reply = f"It's $99 ({PAGE}, https://b.dev/x)."
    other = opened("https://b.dev/x", "Never.")
    assert check_sources(reply, [part(RULES, more=6_000), other]).claims == ()
    assert [claim.found for claim in check_sources(reply, [part(RULES), other]).claims] == [False]


@pytest.mark.parametrize(
    "reply",
    [
        "The page says “We never give any refunds at all”.",  # no link: nobody can say which page
        "According to them:\n\n> Refunds are never given to anyone.\n",
        "You could write: “Thanks for your patience, your refund is on its way.”",
        "The page says it's “best in class”.",  # too short to hold against a page
        "Here's a draft:\n\n> Hi Sara, thanks for getting in touch about the launch.\n",
        'Run `echo "it says hello to all of the world"`.',
    ],
)
def test_wording_that_isnt_quoted_from_anywhere_is_left_alone(reply: str) -> None:
    assert check_sources(reply, [opened(text="Something else.")]).claims == ()


def test_what_the_bot_or_the_person_wrote_is_no_invention_when_its_quoted_back() -> None:
    sent = ToolRecord("gmail.send", "external-send", {"body": "Thursday at 3 PM works for all of us."}, {"sent": True})
    assert check_sources("The email says “Thursday at 3 PM works for all of us”.", [sent]).claims == ()
    given = "Remember: we never ship on a Friday afternoon!"
    assert check_sources("You said “we never ship on a Friday afternoon”.", [opened()], given=given).claims == ()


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
def test_a_number_next_to_a_link_is_looked_for_on_that_page(shape: str, said: str, page: str, found: bool) -> None:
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


def test_an_invented_number_saved_in_a_file_stays_invented() -> None:
    """The bot makes up a figure, saves it, reads it back and cites a real page for it."""
    text = f"Acme's revenue was $9 million ({PAGE})"
    records = [opened(text="Acme makes anvils."), saved(text), read_file(text)]
    check = check_sources(f"Acme's revenue was $9 million ({PAGE}).", records, given="Is it $9 million?")
    assert states(check) == ["opened"]
    assert [(claim.text, claim.found) for claim in check.claims] == [("$9 million", False)]


def test_a_page_botdesk_never_saw_is_neither_a_source_nor_an_invention() -> None:
    curl = ToolRecord("computer.run", "write-internal", {"command": f"curl {PAGE}"}, {"output": "$1,420"})
    for records, given in (([curl], ""), ([opened("https://b.dev/x", "Hi")], f"It's all on {PAGE}")):
        check = check_sources(f"It costs $1,420 ({PAGE}).", records, given=given)
        assert (states(check), check.claims) == (["known"], ())


def test_a_number_from_another_page_isnt_on_this_one() -> None:
    records = [opened(text="Acme makes anvils."), opened("https://b.dev/x", "Revenue: $9 million")]
    assert [c.found for c in check_sources(f"Revenue was $9 million ({PAGE}).", records).claims] == [False]
    both = f"Revenue was $9 million ({PAGE}, https://b.dev/x)."
    assert [c.found for c in check_sources(both, records).claims] == [True]


def test_a_number_in_the_address_or_about_the_answer_isnt_on_the_page() -> None:
    url = "https://acme.dev/reports/7300"
    first = {"url": url, "text": "Acme makes anvils.", "next_start": 8450}
    read = [
        ToolRecord("web.read", "read", {"url": url}, first, outside=True),
        ToolRecord("web.read", "read", {"url": url, "start": 8450}, {"url": url, "text": "The end."}, outside=True),
    ]
    for number in ("7,300", "8,450"):
        check = check_sources(f"They sold {number} anvils ({url}).", read)
        assert [claim.found for claim in check.claims] == [False], number


def test_the_numbers_botdesk_gives_a_pages_links_arent_on_the_page() -> None:
    elements = [f'[{n}] link "Anvils" → https://acme.dev/a/{n}77' for n in range(1, 60)]
    shown = {"url": PAGE, "title": "Acme", "text": "Up 41%. More: https://acme.dev/a/2977", "elements": elements}
    read = [ToolRecord("browser.open", "read", {"url": PAGE}, shown, outside=True)]
    for said, found in (("57%", False), ("5,777", False), ("2,977", False), ("41%", True)):
        assert [c.found for c in check_sources(f"Up {said} ({PAGE}).", read).claims] == [found], said


# Where BotDesk can't look


def test_a_local_agents_reading_is_never_called_invented() -> None:
    step: dict[str, Any] = {"title": f"Fetch {PAGE}"}
    record = ToolRecord("local.claude-code.fetch", "read", step, {"detail": f"{PAGE}: 200 OK"}, outside=True)
    reply = f"It's $99 ({PAGE}), and “cheaper than all of the others” says https://other.dev/review"
    check = check_sources(reply, [record], sees_everything=False)
    assert (check.links, check.claims) == ((), ())  # and never called found on the agent's own word


def test_a_reply_full_of_links_stays_a_short_list() -> None:
    reply = "\n".join(f"- {n * 100 + 13} at https://made-up.dev/{n}" for n in range(200))
    check = check_sources(reply, [opened(text="Nothing.")])
    assert len(check.links) == 20
    reply = "\n".join(f"- {n * 100 + 13} at {PAGE}" for n in range(200))
    assert len(check_sources(reply, [opened(text="Nothing.")]).claims) == 20
