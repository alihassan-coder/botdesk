"""The bot's own browser on a member's computer (ADR 0058): the app says what's about to happen there, and the
server decides what goes on, what a person is asked about, and what "always allow on this site" covers."""

from typing import Any

import pytest
from sqlalchemy import select

from src.models import ApprovalRule, Run
from tests.local_agents.conftest import Desk
from tests.local_agents.desktops import DESKTOP, bearer

SHOP = "shop.example.com"


async def working(desk: Desk, level: str = "ask-before-acting", *, message: str = "Find me shoes") -> dict[str, Any]:
    await desk.bot(security_level=level)
    await desk.send(await desk.dm(), message)
    return await desk.take_turn()


async def ask(desk: Desk, turn: dict[str, Any], kind: str, request_id: str, **about: str) -> dict[str, Any]:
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
