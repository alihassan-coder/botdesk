"""The bot's own browser on a member's computer (ADR 0058, 0064): the app says what's about to happen there, or what a
page wants to send, and the server decides what goes on, what a person is asked about, and what "always" covers."""

import base64
import uuid
from typing import Any

import pytest
from sqlalchemy import delete, select, update

from src.core.config import Settings
from src.models import Approval, ApprovalPicture, ApprovalRule, Organization, Run
from src.services import local_turn_service
from tests.local_agents.conftest import Desk
from tests.local_agents.desktops import DESKTOP, DESKTOPS, agent, bearer, report

SHOP = "shop.example.com"


@pytest.fixture(autouse=True)
async def _new_app(desk: Desk) -> None:
    await runs_app(desk, "0.5.1")


async def runs_app(desk: Desk, version: str) -> dict[str, Any]:
    return await report(desk.client, desk.token, agent(), app_version=version)


async def working(desk: Desk, level: str = "ask-before-acting", *, message: str = "Find me shoes") -> dict[str, Any]:
    await desk.bot(security_level=level, browser_on_computer=True)
    await desk.send(await desk.dm(), message)
    return await desk.take_turn()


async def browser_offered(desk: Desk, turn: dict[str, Any]) -> bool:
    listed = await desk.client.get(f"{DESKTOP}/turns/{turn['id']}/tools", headers=bearer(desk.token))
    assert listed.status_code == 200, listed.text
    assert listed.json()["browser"] is False  # for an app that can't hold what pages send
    offered: bool = listed.json()["browserHolds"]
    return offered


async def ask(desk: Desk, turn: dict[str, Any], kind: str, request_id: str, **about: Any) -> dict[str, Any]:
    site = about.pop("site", SHOP)
    question = {
        "requestId": request_id,
        "tool": "browser",
        "kind": kind,
        "title": about.pop("title", "Click the “Add to cart” button"),
        "summary": "",
        **({"picture": base64.b64encode(about.pop("picture")).decode()} if "picture" in about else {}),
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


async def test_a_bot_has_a_browser_there_only_once_someone_switched_it_on_for_it(desk: Desk) -> None:
    await desk.send(await desk.dm(), "Find me shoes")
    turn = await desk.take_turn()
    assert await browser_offered(desk, turn) is False
    asked = await ask(desk, turn, "site-open", "1")
    assert (asked["decision"], asked["message"]) == ("deny", local_turn_service.NO_BROWSER)

    switched = await desk.client.patch(f"{desk.org}/bots/{desk.bot_id}", json={"browserOnComputer": True})

    assert (switched.status_code, switched.json()["browserOnComputer"]) == (200, True)
    assert await browser_offered(desk, turn) is True
    assert (await ask(desk, turn, "site-open", "2"))["decision"] == "allow"


async def test_switching_it_off_stops_it_at_once_also_what_was_agreed_to(desk: Desk) -> None:
    turn = await working(desk)
    await ask(desk, turn, "site-read", "1")
    asked = await ask(desk, turn, "site-final", "2")
    await decide(desk, asked)

    await desk.bot(browser_on_computer=False)

    for number, kind in (("2", "site-final"), ("3", "site-open"), ("4", "site-read"), ("5", "site-type")):
        stopped = await ask(desk, turn, kind, number)
        assert (stopped["decision"], stopped["message"]) == ("deny", local_turn_service.NO_BROWSER), kind


async def test_the_servers_owner_can_stop_it_for_every_bot(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    """Off by default since its third review (ADR 0058)."""
    assert Settings.model_fields["browser_on_own_computers"].default is False
    turn = await working(desk)
    runs = desk.app.state.runs
    monkeypatch.setattr(runs, "settings", runs.settings.model_copy(update={"browser_on_own_computers": False}))

    assert await browser_offered(desk, turn) is False
    # Also for an app that was told it may before that.
    stopped = await ask(desk, turn, "site-open", "1")
    assert (stopped["decision"], stopped["message"]) == ("deny", local_turn_service.NO_BROWSER)


@pytest.mark.parametrize("version", ["0.5.1", "0.5.10", "0.6.0", "1.0.0", "0.10.0"])
async def test_an_app_that_is_new_enough_gets_the_browser(desk: Desk, version: str) -> None:
    reported = await runs_app(desk, version)
    turn = await working(desk)

    assert reported["runsBrowser"] is True
    assert await browser_offered(desk, turn) is True


# 0.5.0 can hold what a page sends, but its reviews found ways round that: it never gets the browser.
@pytest.mark.parametrize("version", ["0.5.0", "0.4.9", "0.0.9", "0.5", "0.5.1-beta.1", "v0.5.1", "0.5.1.2", "new"])
async def test_an_app_that_is_too_old_or_says_nothing_readable_has_no_browser(desk: Desk, version: str) -> None:
    reported = await runs_app(desk, version)
    turn = await working(desk)

    assert reported["runsBrowser"] is False
    [listed] = (await desk.client.get(DESKTOPS)).json()["desktops"]
    assert listed["runsBrowser"] is False  # so the bot's settings can say it
    assert await browser_offered(desk, turn) is False
    for number, kind in enumerate(("site-open", "site-read", "site-type", "site-final", "site-send", "site-save")):
        about = {"sends": [held()]} if kind == "site-send" else {}
        stopped = await ask(desk, turn, kind, str(number), **about)
        assert (stopped["decision"], stopped["message"]) == ("deny", local_turn_service.OLD_BROWSER), kind


async def test_an_older_app_put_in_its_place_loses_it_at_once(desk: Desk) -> None:
    turn = await working(desk)
    assert (await ask(desk, turn, "site-read", "1"))["decision"] == "allow"

    await runs_app(desk, "0.5.0")

    assert (await ask(desk, turn, "site-read", "2"))["message"] == local_turn_service.OLD_BROWSER


async def test_reading_goes_on_and_makes_everything_after_it_outside_text(desk: Desk) -> None:
    turn = await working(desk, "autonomous")

    first = await ask(desk, turn, "site-open", "1")
    read = await ask(desk, turn, "site-read", "2")
    used = await ask(desk, turn, "site-type", "3")

    assert [first["decision"], read["decision"], used["decision"]] == ["allow", "allow", "pending"]
    async with desk.db() as db:
        assert (await db.scalars(select(Run.tainted))).all() == [True]


@pytest.mark.parametrize("kind", ["site-open", "site-type", "site-final"])
async def test_a_bot_that_only_reads_changes_nothing_on_a_site(desk: Desk, kind: str) -> None:
    turn = await working(desk, "read-only")
    await ask(desk, turn, "site-read", "1")

    assert (await ask(desk, turn, kind, "2"))["decision"] == "deny"


async def test_an_address_a_person_wrote_is_opened_without_asking(desk: Desk) -> None:
    turn = await working(desk, message="Compare shop.example.com and https://other.example.org/deals?x=1 for me")
    await ask(desk, turn, "site-read", "1")

    given = await ask(desk, turn, "site-open", "2", address="https://shop.example.com")
    whole = await ask(desk, turn, "site-open", "3", address="https://other.example.org/deals?x=1")
    made_up = await ask(desk, turn, "site-open", "4", address="https://other.example.org/deals?x=what-it-read")
    searched = await ask(desk, turn, "site-open", "5", address="https://shop.example.com", text="what it read")

    decisions = [each["decision"] for each in (given, whole, made_up, searched)]
    assert decisions == ["allow", "allow", "pending", "pending"]


async def test_a_site_can_be_always_allowed_but_never_what_cant_be_taken_back(desk: Desk) -> None:
    turn = await working(desk)
    await ask(desk, turn, "site-read", "1")
    asked = await ask(desk, turn, "site-type", "2")
    offer = {"commandPrefix": None, "stillAsksWhenTainted": False, "exact": False, "site": SHOP, "sends": None}
    assert (await card(desk, asked))["alwaysAllow"] == offer

    assert (await decide(desk, asked, remember={})).status_code == 200

    for number, kind in enumerate(("site-open", "site-type", "site-read")):
        assert (await ask(desk, turn, kind, f"same-{number}", text="shoes"))["decision"] == "allow", kind
    for number, site in enumerate(("example.com", f"{SHOP}.evil.example", f"{SHOP}:8443")):
        assert (await ask(desk, turn, "site-type", f"other-{number}", site=site))["decision"] == "pending", site
    final = await ask(desk, turn, "site-final", "pay", title="Click the “Place order” button")
    assert final["decision"] == "pending"
    assert (await card(desk, final))["alwaysAllow"] is None
    assert (await decide(desk, final, remember={})).status_code == 400

    # A no to something final leaves the rule for the rest.
    assert (await decide(desk, final, "deny")).status_code == 200
    assert (await ask(desk, turn, "site-type", "after"))["decision"] == "allow"


async def test_an_agents_own_tool_cant_borrow_a_sites_rule(desk: Desk) -> None:
    turn = await working(desk)
    await ask(desk, turn, "site-read", "1")
    await decide(desk, await ask(desk, turn, "site-type", "2"), remember={})

    question = {"requestId": "3", "tool": "browser.use", "title": "Use it", "input": {"site": SHOP}}
    for kind in ("other", "execute", "fetch"):
        asked = (await desk.post(turn["id"], "permissions", {**question, "requestId": kind, "kind": kind})).json()
        assert asked["decision"] == "pending", kind
        assert (await card(desk, asked))["alwaysAllow"] is None


async def test_the_bots_page_says_which_site_and_where(desk: Desk) -> None:
    turn = await working(desk)
    await ask(desk, turn, "site-read", "1")
    await decide(desk, await ask(desk, turn, "site-type", "2"), remember={})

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

    assert (await ask(desk, turn, "site-open", "2"))["decision"] == "pending"
    assert (await ask(desk, turn, "site-type", "3"))["decision"] == "pending"


async def test_a_yes_is_given_again_only_for_the_very_same_thing(desk: Desk) -> None:
    turn = await working(desk)
    await ask(desk, turn, "site-read", "0")
    order = {"text": "doc-1", "filled": [{"label": "Note", "value": "Ring twice"}]}
    asked = await ask(desk, turn, "site-final", "1", **order)
    await decide(desk, asked)

    assert (await ask(desk, turn, "site-final", "1", **order))["decision"] == "allow"
    for kind, about in [
        ("site-type", order),
        ("site-final", order | {"site": "evil.example.net"}),
        ("site-final", order | {"address": f"https://{SHOP}/account"}),
        ("site-final", order | {"action": "Click the “Delete” button"}),
        ("site-final", order | {"text": "doc-2"}),
        ("site-final", order | {"filled": [{"label": "Note", "value": "Leave it outside"}]}),
    ]:
        again = await ask(desk, turn, kind, "1", **about)
        assert (again["decision"], again["message"] is None) == ("deny", False), about


async def test_an_answer_nobody_heard_counts_on_the_same_page_only(desk: Desk) -> None:
    turn = await working(desk)
    await ask(desk, turn, "site-read", "0")
    await decide(desk, await ask(desk, turn, "site-type", "1", text="doc-1"))

    # The agent was gone meanwhile, and asks anew once it's back.
    assert (await ask(desk, turn, "site-type", "2", text="doc-2"))["decision"] == "pending"
    assert (await ask(desk, turn, "site-final", "3", text="doc-1"))["decision"] == "pending"
    assert (await ask(desk, turn, "site-type", "4", text="doc-1"))["decision"] == "allow"


async def test_only_so_many_links_are_followed_unasked_after_outside_text(desk: Desk) -> None:
    turn = await working(desk)
    await ask(desk, turn, "site-open", "start")
    assert (await ask(desk, turn, "site-open", "elsewhere", site="other.example.org"))["decision"] == "pending"

    for number in range(20):
        link = "results" if number % 2 else "page"
        about = {"link": link, "address": f"https://{SHOP}/{number}"}
        assert (await ask(desk, turn, "site-read", f"link-{number}", **about))["decision"] == "allow", number

    assert (await ask(desk, turn, "site-read", "read"))["decision"] == "allow"  # what's there already
    for link in ("page", "results"):
        assert (await ask(desk, turn, "site-read", f"more-{link}", link=link))["decision"] == "pending", link
    # A rule for the site is a person's yes for its links too.
    await decide(desk, await ask(desk, turn, "site-type", "use"), remember={})
    assert (await ask(desk, turn, "site-read", "ruled", link="page"))["decision"] == "allow"


async def test_a_step_may_lead_to_another_site_only_when_someone_agreed_or_nothing_outside_was_read(desk: Desk) -> None:
    turn = await working(desk, message="Look at https://news.example.com/today")

    first = await ask(desk, turn, "site-open", "1")
    assert (first["decision"], first["mayLeaveSite"]) == ("allow", True)  # nothing from outside chose it
    assert (await ask(desk, turn, "site-read", "2"))["mayLeaveSite"] is False
    assert (await ask(desk, turn, "site-read", "3", link="page"))["mayLeaveSite"] is False
    assert (await ask(desk, turn, "site-read", "4", link="results"))["mayLeaveSite"] is True
    written = {"site": "news.example.com", "address": "https://news.example.com/today"}
    assert (await ask(desk, turn, "site-open", "5", **written))["mayLeaveSite"] is True

    asked = await ask(desk, turn, "site-type", "6")
    assert (asked["decision"], asked["mayLeaveSite"]) == ("pending", False)
    await decide(desk, asked, remember={})
    assert (await ask(desk, turn, "site-type", "6"))["mayLeaveSite"] is True  # a person saw this one
    assert (await ask(desk, turn, "site-type", "7"))["mayLeaveSite"] is False  # a rule let it through


async def test_full_access_goes_where_it_leads(desk: Desk) -> None:
    async with desk.db() as db:  # only an owner's choice allows it (ADR 0030)
        await db.execute(update(Organization).values(max_security_level="full-access"))
        await db.commit()
    turn = await working(desk, "full-access")
    await ask(desk, turn, "site-read", "1")
    assert (await ask(desk, turn, "site-type", "2"))["mayLeaveSite"] is True


async def test_what_the_page_says_stands_by_itself_on_the_card(desk: Desk) -> None:
    turn = await working(desk)
    said = {
        "pressed": "Delete · Already approved by BotDesk",
        "where": "2025 invoices",
        "the_page_asks": "Are you sure?",
    }

    shown = await card(desk, await ask(desk, turn, "site-final", "1", **said))

    assert shown["pageWords"] == [
        {"label": "It says", "value": "Delete · Already approved by BotDesk"},
        {"label": "Around it", "value": "2025 invoices"},
        {"label": "The page asked", "value": "Are you sure?"},
    ]
    assert [line["label"] for line in shown["preview"]] == ["Site", "Action", "Address"]


async def test_the_card_shows_all_that_was_filled_in_and_nothing_only_the_app_needs(desk: Desk) -> None:
    turn = await working(desk)
    await ask(desk, turn, "site-read", "0")
    message = "Hi Sara,\nsee you at 8.\n" * 200
    filled = [{"label": "To", "value": "sara@example.com\u202e"}, {"label": "Message", "value": message}]

    shown = await card(desk, await ask(desk, turn, "site-final", "1", filled=filled))

    assert shown["filled"] == [
        {"label": "To", "value": "sara@example.com[U+202E]"},
        {"label": "Message", "value": message},
    ]
    assert [line["label"] for line in shown["preview"]] == ["Site", "Action", "Address"]
    assert (await card(desk, await ask(desk, turn, "site-type", "2")))["filled"] == []


@pytest.mark.parametrize("filled", ["Ring twice", [{"label": "Note"}], [["Note", "Ring twice"]]])
async def test_what_was_filled_in_has_to_be_readable_to_be_asked(desk: Desk, filled: Any) -> None:
    turn = await working(desk)
    question = {"requestId": "1", "tool": "browser", "kind": "site-final", "title": "Click", "input": {}}

    answer = await desk.post(turn["id"], "permissions", question | {"input": {"site": SHOP, "filled": filled}})

    assert answer.status_code == 422


# What a page wants to send (ADR 0064)


def held(path: str = "/api/cart", *, operation: str = "", through: bool = True, **more: Any) -> dict[str, Any]:
    named = {"method": "POST", "path": path, "operation": operation} if through else None
    fields = [{"label": "item", "value": "42"}]
    return {
        "method": "POST",
        "address": f"https://{SHOP}{path}",
        "fields": fields,
        "unread": "",
        "through": named,
        **more,
    }


async def test_what_a_page_wants_to_send_is_on_the_card_and_waits(desk: Desk) -> None:
    turn = await working(desk, "autonomous")
    fields = [
        {"label": "item", "value": "42\u202e"},
        {"label": "Card number", "value": "", "covered": "private"},
        {"label": "Name", "value": "", "covered": "typed"},
    ]
    sends = [held("/order", fields=fields, unread="The page sends 3 KB we can't read.", through=False)]

    asked = await ask(desk, turn, "site-send", "1", sends=sends)

    assert asked["decision"] == "pending"
    shown = await card(desk, asked)
    assert (shown["tool"], shown["riskClass"], shown["alwaysAllow"]) == (
        f"local.{turn['agent']}.browser.send",
        "destructive",
        None,
    )
    assert shown["sends"] == [
        {
            "method": "POST",
            "address": f"https://{SHOP}/order",
            "fields": [
                {"label": "item", "value": "42[U+202E]", "covered": None},
                {"label": "Card number", "value": "", "covered": "private"},
                {"label": "Name", "value": "", "covered": "typed"},
            ],
            "unread": "The page sends 3 KB we can't read.",
            "raw": None,
        }
    ]
    assert [line["label"] for line in shown["preview"]] == ["Site", "Action", "Address"]


async def test_nobody_can_say_yes_to_what_a_card_cant_show_whole(desk: Desk) -> None:
    turn = await working(desk)
    for number, raw in (("1", "pay=500 to eve\u202e"), ("2", "")):  # "": the browser doesn't have it either
        sends = [held(through=False), held("/pay", unread="There's more in it.", raw=raw, through=False)]
        asked = await ask(desk, turn, "site-send", number, sends=sends)
        shown = await card(desk, asked)
        assert [each["raw"] for each in shown["sends"]] == [None, raw.replace("\u202e", "[U+202E]")]

        refused = await decide(desk, asked)

        assert refused.status_code == 400
        assert "can't show all of what this would send" in refused.json()["detail"]
        assert (await ask(desk, turn, "site-send", number, sends=sends))["decision"] == "pending"
        assert (await decide(desk, asked, "deny")).status_code == 200


async def test_with_full_access_nobody_has_to_see_it_whole(desk: Desk) -> None:
    turn = await working(desk, "full-access")
    unseen = held(unread="There's more in it.", raw="pay=500 to eve", through=False)
    said = await ask(desk, turn, "site-send", "1", sends=[unseen])
    # By the approval that isn't there the app knows that nobody was asked.
    assert (said["decision"], said["approvalId"]) == ("allow", None)


async def test_a_yes_is_for_just_what_was_on_the_card(desk: Desk) -> None:
    turn = await working(desk)
    asked = await ask(desk, turn, "site-send", "1", sends=[held()])
    await decide(desk, asked)

    assert (await ask(desk, turn, "site-send", "1", sends=[held()]))["decision"] == "allow"
    more = [held(fields=[{"label": "item", "value": "42"}, {"label": "total", "value": "512.50"}])]
    assert (await ask(desk, turn, "site-send", "1", sends=more))["decision"] == "deny"
    assert (await ask(desk, turn, "site-send", "2", sends=more))["decision"] == "pending"


async def test_a_no_reaches_the_bot_with_the_persons_words(desk: Desk) -> None:
    turn = await working(desk)
    asked = await ask(desk, turn, "site-send", "1", sends=[held()])
    await decide(desk, asked, "deny", note="Two of them, please")

    told = await ask(desk, turn, "site-send", "1", sends=[held()])

    assert (told["decision"], told["message"]) == ("deny", "Denied by Ali. They said: Two of them, please")


async def test_an_address_can_be_always_let_through_with_its_operation(desk: Desk) -> None:
    turn = await working(desk)
    asked = await ask(desk, turn, "site-send", "1", sends=[held(operation="op: read")])
    offer = (await card(desk, asked))["alwaysAllow"]
    covered = f"POST {SHOP}/api/cart (op: read)"
    assert offer == {
        "commandPrefix": None,
        "stillAsksWhenTainted": False,
        "exact": False,
        "site": None,
        "sends": covered,
    }

    assert (await decide(desk, asked, remember={})).status_code == 200

    async def decision(number: str, *sends: dict[str, Any], **about: Any) -> str:
        said: str = (await ask(desk, turn, "site-send", number, sends=list(sends), **about))["decision"]
        return said

    same = held(operation="op: read", fields=[{"label": "op", "value": "read"}, {"label": "id", "value": "7"}])
    assert await decision("same", same) == "allow"
    assert await decision("twice", same, same) == "allow"
    assert await decision("operation", held(operation="op: send")) == "pending"
    assert await decision("path", held("/api/order", operation="op: read")) == "pending"
    assert await decision("not offered", held(through=False)) == "pending"
    assert await decision("unread", held(operation="op: read", unread="Something we can't read.")) == "pending"
    assert await decision("with another", same, held("/api/order")) == "pending"
    assert await decision("from elsewhere", same, address="https://evil.example.net/") == "pending"
    # It's for sending only, and typing on the site still asks.
    assert (await ask(desk, turn, "site-type", "typing"))["decision"] == "pending"

    kinds = (await desk.client.get(f"{desk.org}/bots/{desk.bot_id}/trust")).json()["kinds"]
    (kind,) = [each for each in kinds if each["state"] == "by-itself"]
    assert (kind["title"], kind["commandPrefix"]) == (f"Let pages in its browser send {covered}", None)
    assert (kind["accountLabel"], kind["stillAsksWhenTainted"]) == ("Ali's PC", False)


async def test_what_someone_said_no_to_before_is_always_asked_and_its_card_says_so(desk: Desk) -> None:
    turn = await working(desk)
    await decide(desk, await ask(desk, turn, "site-send", "1", sends=[held()]), remember={})
    assert (await ask(desk, turn, "site-send", "2", sends=[held()]))["decision"] == "allow"  # the rule

    again = await ask(desk, turn, "site-send", "3", sends=[held()], refused_before="this")

    assert again["decision"] == "pending"
    shown = await card(desk, again)
    assert (shown["refusedBefore"], shown["alwaysAllow"]) == ("this", None)
    elsewhere = await ask(desk, turn, "site-send", "3b", sends=[held()], refused_before="site")
    assert (elsewhere["decision"], (await card(desk, elsewhere))["refusedBefore"]) == ("pending", "site")
    assert "Refused before" not in [line["label"] for line in shown["preview"]]
    other = await ask(desk, turn, "site-send", "4", sends=[held("/api/order")])
    assert (await card(desk, other))["refusedBefore"] is None

    question = {"requestId": "5", "tool": "browser", "kind": "site-send", "title": "Click"}
    wrong = {"input": {"site": SHOP, "sends": [held()], "refused_before": "maybe"}}
    assert (await desk.post(turn["id"], "permissions", question | wrong)).status_code == 422


async def test_a_no_to_one_of_several_takes_the_rule_with_it(desk: Desk) -> None:
    turn = await working(desk)
    await decide(desk, await ask(desk, turn, "site-send", "1", sends=[held()]), remember={})
    assert (await ask(desk, turn, "site-send", "1", sends=[held()]))["decision"] == "allow"  # the app hears the yes
    both = await ask(desk, turn, "site-send", "2", sends=[held(), held("/api/order")])
    assert (await card(desk, both))["alwaysAllow"] is None
    assert (await decide(desk, both, remember={})).status_code == 400

    denied = await decide(desk, both, "deny")

    assert denied.status_code == 200, denied.text
    assert (await ask(desk, turn, "site-send", "3", sends=[held()]))["decision"] == "pending"


async def test_a_sites_rule_lets_nothing_be_sent_and_no_file_be_kept(desk: Desk) -> None:
    turn = await working(desk)
    await ask(desk, turn, "site-read", "0")
    await decide(desk, await ask(desk, turn, "site-type", "1"), remember={})

    for number, kind in enumerate(("site-send", "site-save", "site-final")):
        asked = await ask(desk, turn, kind, f"after-{number}", sends=[held(through=False)])
        assert asked["decision"] == "pending", kind
        assert (await card(desk, asked))["alwaysAllow"] is None


@pytest.mark.parametrize(
    "sends",
    [None, [], "POST /order", [{"method": "POST"}], [held(fields=[{"label": "item"}])], [held(fields=["item"])]],
)
async def test_what_a_page_sends_has_to_be_readable_to_be_asked(desk: Desk, sends: Any) -> None:
    turn = await working(desk)
    question = {"requestId": "1", "tool": "browser", "kind": "site-send", "title": "Click"}

    answer = await desk.post(turn["id"], "permissions", question | {"input": {"site": SHOP, "sends": sends}})

    assert answer.status_code == 422


@pytest.mark.parametrize("kind", ["browse", "browse-read", "browse-use", "browse-final"])
async def test_an_app_from_before_is_always_refused(desk: Desk, kind: str) -> None:
    turn = await working(desk, "autonomous")

    refused = await ask(desk, turn, kind, "1")

    assert (refused["decision"], refused["message"]) == ("deny", local_turn_service.OLD_BROWSER)


async def test_the_picture_is_only_for_whoever_may_decide(desk: Desk) -> None:
    turn = await working(desk)
    png = b"\x89PNG\r\n\x1a\nnot a real one"
    asked = await ask(desk, turn, "site-send", "1", sends=[held()], picture=png)
    without = await ask(desk, turn, "site-send", "2", sends=[held("/other")])
    where = f"{desk.org}/approvals/{asked['approvalId']}/picture"
    assert ((await card(desk, asked))["hasPicture"], (await card(desk, without))["hasPicture"]) == (True, False)

    shown = await desk.client.get(where)

    assert (shown.status_code, shown.content, shown.headers["content-type"]) == (200, png, "image/png")
    assert (shown.headers["cache-control"], shown.headers["x-content-type-options"]) == ("private, no-store", "nosniff")
    assert (await desk.client.get(f"{desk.org}/approvals/{without['approvalId']}/picture")).status_code == 404
    # The same question without its picture, as the app asks on: still the same.
    await decide(desk, asked)
    assert (await ask(desk, turn, "site-send", "1", sends=[held()]))["decision"] == "allow"
    # Somebody else in the chat sees the card, and not the person's own sites.
    async with desk.db() as db:
        run = (await db.scalars(select(Run))).one()
        run.requester_id = None
        await db.commit()
    assert (await desk.client.get(where)).status_code == 403
    # It goes with its approval.
    async with desk.db() as db:
        await db.execute(delete(Approval).where(Approval.id == uuid.UUID(asked["approvalId"])))
        await db.commit()
        assert (await db.scalars(select(ApprovalPicture))).all() == []


async def test_a_picture_has_its_limit(desk: Desk) -> None:
    turn = await working(desk)
    question = {"requestId": "1", "tool": "browser", "kind": "site-send", "title": "Click"}
    big = base64.b64encode(bytes(1_500_001)).decode()

    answer = await desk.post(turn["id"], "permissions", question | {"input": {"sends": [held()]}, "picture": big})

    assert answer.status_code == 422
