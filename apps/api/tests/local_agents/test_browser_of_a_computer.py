"""The bot's own browser on a member's computer (ADR 0058): the app says what's about to happen there, and the
server decides what goes on, what a person is asked about, and what "always allow on this site" covers."""

from typing import Any

import pytest
from sqlalchemy import select, update

from src.core.config import Settings
from src.models import ApprovalRule, Organization, Run
from tests.local_agents.conftest import Desk
from tests.local_agents.desktops import DESKTOP, bearer

SHOP = "shop.example.com"


async def working(desk: Desk, level: str = "ask-before-acting", *, message: str = "Find me shoes") -> dict[str, Any]:
    await desk.bot(security_level=level)
    await desk.send(await desk.dm(), message)
    return await desk.take_turn()


async def ask(desk: Desk, turn: dict[str, Any], kind: str, request_id: str, **about: Any) -> dict[str, Any]:
    site = about.pop("site", SHOP)
    question = {
        "requestId": request_id,
        "tool": "browser",
        "kind": kind,
        "title": about.pop("title", "Click the “Add to cart” button"),
        "summary": "",
        "input": {"site": site, "action": "…", "address": f"https://{site}/", **about},
    }
    answer = await desk.post(turn["id"], "permissions", question)
    assert answer.status_code == 200, answer.text
    asked: dict[str, Any] = answer.json()
    return asked


async def decide(desk: Desk, asked: dict[str, Any], decision: str = "approve", **more: Any) -> Any:
    return await desk.client.post(
        f"{desk.org}/approvals/{asked['approvalId']}/decide", json={"decision": decision, **more}
    )


async def card(desk: Desk, asked: dict[str, Any]) -> dict[str, Any]:
    shown: dict[str, Any] = (await desk.client.get(f"{desk.org}/approvals/{asked['approvalId']}")).json()
    return shown


async def test_the_app_is_told_that_its_browser_is_understood_here(desk: Desk) -> None:
    turn = await working(desk)

    listed = await desk.client.get(f"{DESKTOP}/turns/{turn['id']}/tools", headers=bearer(desk.token))

    assert listed.json()["browser"] is True


async def test_a_server_offers_it_only_when_its_owner_switched_it_on(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Off until what its second review found is fixed (ADR 0058)."""
    assert Settings.model_fields["browser_on_own_computers"].default is False
    turn = await working(desk)
    runs = desk.app.state.runs
    monkeypatch.setattr(runs, "settings", runs.settings.model_copy(update={"browser_on_own_computers": False}))

    listed = await desk.client.get(f"{DESKTOP}/turns/{turn['id']}/tools", headers=bearer(desk.token))

    assert listed.json()["browser"] is False


async def test_reading_goes_on_and_makes_everything_after_it_outside_text(desk: Desk) -> None:
    turn = await working(desk, "autonomous")

    first = await ask(desk, turn, "browse", "1")
    read = await ask(desk, turn, "browse-read", "2")
    used = await ask(desk, turn, "browse-use", "3")

    assert [first["decision"], read["decision"], used["decision"]] == ["allow", "allow", "pending"]
    async with desk.db() as db:
        assert (await db.scalars(select(Run.tainted))).all() == [True]


@pytest.mark.parametrize("kind", ["browse", "browse-use", "browse-final"])
async def test_a_bot_that_only_reads_changes_nothing_on_a_site(desk: Desk, kind: str) -> None:
    turn = await working(desk, "read-only")
    await ask(desk, turn, "browse-read", "1")

    assert (await ask(desk, turn, kind, "2"))["decision"] == "deny"


async def test_an_address_a_person_wrote_is_opened_without_asking(desk: Desk) -> None:
    turn = await working(desk, message="Compare shop.example.com and https://other.example.org/deals?x=1 for me")
    await ask(desk, turn, "browse-read", "1")

    given = await ask(desk, turn, "browse", "2", address="https://shop.example.com")
    whole = await ask(desk, turn, "browse", "3", address="https://other.example.org/deals?x=1")
    made_up = await ask(desk, turn, "browse", "4", address="https://other.example.org/deals?x=what-it-read")
    searched = await ask(desk, turn, "browse", "5", address="https://shop.example.com", text="what it read")

    decisions = [each["decision"] for each in (given, whole, made_up, searched)]
    assert decisions == ["allow", "allow", "pending", "pending"]


async def test_a_site_can_be_always_allowed_but_never_what_cant_be_taken_back(desk: Desk) -> None:
    turn = await working(desk)
    await ask(desk, turn, "browse-read", "1")
    asked = await ask(desk, turn, "browse-use", "2")
    offer = {"commandPrefix": None, "stillAsksWhenTainted": False, "exact": False, "site": SHOP}
    assert (await card(desk, asked))["alwaysAllow"] == offer

    assert (await decide(desk, asked, remember={})).status_code == 200

    for number, kind in enumerate(("browse", "browse-use", "browse-read")):
        assert (await ask(desk, turn, kind, f"same-{number}", text="shoes"))["decision"] == "allow", kind
    for number, site in enumerate(("example.com", f"{SHOP}.evil.example", f"{SHOP}:8443")):
        assert (await ask(desk, turn, "browse-use", f"other-{number}", site=site))["decision"] == "pending", site
    final = await ask(desk, turn, "browse-final", "pay", title="Click the “Place order” button")
    assert final["decision"] == "pending"
    assert (await card(desk, final))["alwaysAllow"] is None
    assert (await decide(desk, final, remember={})).status_code == 400

    # A no to something final leaves the rule for the rest.
    assert (await decide(desk, final, "deny")).status_code == 200
    assert (await ask(desk, turn, "browse-use", "after"))["decision"] == "allow"


async def test_an_agents_own_tool_cant_borrow_a_sites_rule(desk: Desk) -> None:
    turn = await working(desk)
    await ask(desk, turn, "browse-read", "1")
    await decide(desk, await ask(desk, turn, "browse-use", "2"), remember={})

    question = {"requestId": "3", "tool": "browser.use", "title": "Use it", "input": {"site": SHOP}}
    for kind in ("other", "execute", "fetch"):
        asked = (await desk.post(turn["id"], "permissions", {**question, "requestId": kind, "kind": kind})).json()
        assert asked["decision"] == "pending", kind
        assert (await card(desk, asked))["alwaysAllow"] is None


async def test_the_bots_page_says_which_site_and_where(desk: Desk) -> None:
    turn = await working(desk)
    await ask(desk, turn, "browse-read", "1")
    await decide(desk, await ask(desk, turn, "browse-use", "2"), remember={})

    kinds = (await desk.client.get(f"{desk.org}/bots/{desk.bot_id}/trust")).json()["kinds"]

    (kind,) = [each for each in kinds if each["state"] == "by-itself"]
    assert (kind["title"], kind["commandPrefix"], kind["exact"]) == (f"Use {SHOP} in its browser", None, False)
    assert (kind["accountLabel"], kind["stillAsksWhenTainted"]) == ("Ali's PC", False)
    async with desk.db() as db:
        rule = (await db.scalars(select(ApprovalRule))).one()
        assert (rule.command_prefix, str(rule.desktop_id)) == (SHOP, desk.desktop["id"])


async def test_what_it_read_on_the_computer_doesnt_go_to_a_site_unasked(desk: Desk) -> None:
    turn = await working(desk, "autonomous")
    read = {"requestId": "1", "tool": "Read", "kind": "read", "title": "Read taxes.pdf", "input": {"path": "taxes.pdf"}}
    assert (await desk.post(turn["id"], "permissions", read)).json()["decision"] == "allow"

    assert (await ask(desk, turn, "browse", "2"))["decision"] == "pending"
    assert (await ask(desk, turn, "browse-use", "3"))["decision"] == "pending"


async def test_a_yes_is_given_again_only_for_the_very_same_thing(desk: Desk) -> None:
    turn = await working(desk)
    await ask(desk, turn, "browse-read", "0")
    order = {"document": "doc-1", "filled": [{"label": "Note", "value": "Ring twice"}]}
    asked = await ask(desk, turn, "browse-final", "1", **order)
    await decide(desk, asked)

    assert (await ask(desk, turn, "browse-final", "1", **order))["decision"] == "allow"
    for kind, about in [
        ("browse-use", order),
        ("browse-final", order | {"site": "evil.example.net"}),
        ("browse-final", order | {"address": f"https://{SHOP}/account"}),
        ("browse-final", order | {"action": "Click the “Delete” button"}),
        ("browse-final", order | {"document": "doc-2"}),
        ("browse-final", order | {"filled": [{"label": "Note", "value": "Leave it outside"}]}),
    ]:
        again = await ask(desk, turn, kind, "1", **about)
        assert (again["decision"], again["message"] is None) == ("deny", False), about


async def test_an_answer_nobody_heard_counts_on_the_same_page_only(desk: Desk) -> None:
    turn = await working(desk)
    await ask(desk, turn, "browse-read", "0")
    await decide(desk, await ask(desk, turn, "browse-use", "1", document="doc-1"))

    # The agent was gone meanwhile, and asks anew once it's back.
    assert (await ask(desk, turn, "browse-use", "2", document="doc-2"))["decision"] == "pending"
    assert (await ask(desk, turn, "browse-final", "3", document="doc-1"))["decision"] == "pending"
    assert (await ask(desk, turn, "browse-use", "4", document="doc-1"))["decision"] == "allow"


async def test_only_so_many_links_are_followed_unasked_after_outside_text(desk: Desk) -> None:
    turn = await working(desk)
    await ask(desk, turn, "browse", "start")
    assert (await ask(desk, turn, "browse", "elsewhere", site="other.example.org"))["decision"] == "pending"

    for number in range(20):
        link = "results" if number % 2 else "page"
        about = {"link": link, "address": f"https://{SHOP}/{number}"}
        assert (await ask(desk, turn, "browse-read", f"link-{number}", **about))["decision"] == "allow", number

    assert (await ask(desk, turn, "browse-read", "read"))["decision"] == "allow"  # what's there already
    for link in ("page", "results"):
        assert (await ask(desk, turn, "browse-read", f"more-{link}", link=link))["decision"] == "pending", link
    # A rule for the site is a person's yes for its links too.
    await decide(desk, await ask(desk, turn, "browse-use", "use"), remember={})
    assert (await ask(desk, turn, "browse-read", "ruled", link="page"))["decision"] == "allow"


async def test_a_step_may_lead_to_another_site_only_when_someone_agreed_or_nothing_outside_was_read(desk: Desk) -> None:
    turn = await working(desk, message="Look at https://news.example.com/today")

    first = await ask(desk, turn, "browse", "1")
    assert (first["decision"], first["mayLeaveSite"]) == ("allow", True)  # nothing from outside chose it
    assert (await ask(desk, turn, "browse-read", "2"))["mayLeaveSite"] is False
    assert (await ask(desk, turn, "browse-read", "3", link="page"))["mayLeaveSite"] is False
    assert (await ask(desk, turn, "browse-read", "4", link="results"))["mayLeaveSite"] is True
    written = {"site": "news.example.com", "address": "https://news.example.com/today"}
    assert (await ask(desk, turn, "browse", "5", **written))["mayLeaveSite"] is True

    asked = await ask(desk, turn, "browse-use", "6")
    assert (asked["decision"], asked["mayLeaveSite"]) == ("pending", False)
    await decide(desk, asked, remember={})
    assert (await ask(desk, turn, "browse-use", "6"))["mayLeaveSite"] is True  # a person saw this one
    assert (await ask(desk, turn, "browse-use", "7"))["mayLeaveSite"] is False  # a rule let it through


async def test_full_access_goes_where_it_leads(desk: Desk) -> None:
    async with desk.db() as db:  # only an owner's choice allows it (ADR 0030)
        await db.execute(update(Organization).values(max_security_level="full-access"))
        await db.commit()
    turn = await working(desk, "full-access")
    await ask(desk, turn, "browse-read", "1")
    assert (await ask(desk, turn, "browse-use", "2"))["mayLeaveSite"] is True


async def test_the_card_shows_all_that_was_filled_in_and_nothing_only_the_app_needs(desk: Desk) -> None:
    turn = await working(desk)
    await ask(desk, turn, "browse-read", "0")
    message = "Hi Sara,\nsee you at 8.\n" * 200
    filled = [{"label": "To", "value": "sara@example.com\u202e"}, {"label": "Message", "value": message}]

    shown = await card(desk, await ask(desk, turn, "browse-final", "1", document="doc-1", filled=filled))

    assert shown["filled"] == [
        {"label": "To", "value": "sara@example.com[U+202E]"},
        {"label": "Message", "value": message},
    ]
    assert [line["label"] for line in shown["preview"]] == ["Site", "Action", "Address"]
    assert (await card(desk, await ask(desk, turn, "browse-use", "2")))["filled"] == []


@pytest.mark.parametrize("filled", ["Ring twice", [{"label": "Note"}], [["Note", "Ring twice"]]])
async def test_what_was_filled_in_has_to_be_readable_to_be_asked(desk: Desk, filled: Any) -> None:
    turn = await working(desk)
    question = {"requestId": "1", "tool": "browser", "kind": "browse-final", "title": "Click", "input": {}}

    answer = await desk.post(turn["id"], "permissions", question | {"input": {"site": SHOP, "filled": filled}})

    assert answer.status_code == 422
