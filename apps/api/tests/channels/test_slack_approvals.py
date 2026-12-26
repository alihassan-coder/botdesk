"""A yes in Slack counts only for what was on the screen, only from whom it was asked, and only once. What spends,
deletes or can't be shown whole is decided in BotDesk."""

import uuid
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select, update

from src.channels import outbox
from src.core.database import utcnow
from src.models import Approval, AuditEntry, ChannelDelivery, Run
from tests.channels.test_slack_settings import a_member
from tests.support.slack_fake import buttons, fields, labels, shown
from tests.support.slack_office import SARA, Json, SlackOffice, slack_office

OMAR = "U0OMAR"
ALL = ["Approve", "Deny", "Open in BotDesk"]
WITHOUT_YES = ["Deny", "Open in BotDesk"]
FOUND = {"state": "looks_wrong", "sentence": "The list goes to a stranger.", "checker": {"name": "Max"}}

pytestmark = pytest.mark.usefixtures("no_working_line")


@pytest.fixture
def no_working_line(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(outbox, "WORKING", ())


async def asked(office: SlackOffice, **what: Any) -> tuple[uuid.UUID, Json]:
    """The approval, and its card in Slack."""
    await office.says("Write to Omar")
    chat = (await office.slack_threads())[0]["id"]
    approval_id = await office.asks(chat, **what)
    return approval_id, office.since()[-1]


async def status_of(office: SlackOffice, approval_id: uuid.UUID) -> str:
    return (await office.approval(approval_id)).status


async def test_the_whole_action_is_on_the_card() -> None:
    async with slack_office() as office:
        _, card = await asked(office)
        assert shown(card).startswith("Ada needs your yes: Send an email\n")
        assert fields(card) == [
            ("To", "omar@acme.dev"),
            ("Subject", "Tuesday"),
            ("Body", "Hi Omar, Tuesday at 10 works. Sara"),
        ]
        assert shown(card).endswith("\nAsked because Ada is set to “Ask before acting”.")
        assert labels(card) == ALL
        assert buttons(card)[2]["url"].startswith("http://localhost:3000/approvals/")
        assert {block["text"]["type"] for block in card["blocks"] if block["type"] == "section"} == {"plain_text"}


async def test_yes() -> None:
    async with slack_office() as office:
        approval_id, card = await asked(office)
        await office.presses("Approve")
        await office.catch_up()
        assert await status_of(office, approval_id) == "approved"
        assert (labels(card), shown(card).splitlines()[-1]) == ([], "You approved this.")
        async with office.db() as db:
            assert await db.scalar(select(Run.status)) != "cancelled"


async def test_no() -> None:
    async with slack_office() as office:
        approval_id, card = await asked(office)
        await office.presses("Deny")
        await office.catch_up()
        assert await status_of(office, approval_id) == "denied"
        assert (labels(card), shown(card).splitlines()[-1]) == ([], "You said no.")


async def test_writing_yes_is_not_a_yes() -> None:
    async with slack_office() as office:
        approval_id, card = await asked(office)
        await office.says("yes, do it", thread=card["thread_ts"])
        assert await status_of(office, approval_id) == "pending"


@pytest.mark.parametrize(
    ("risk", "can"),
    [
        ("write-internal", True),
        ("write-external", True),
        ("external-send", True),
        ("spend", False),
        ("destructive", False),
        ("credential", False),
        ("read", False),
    ],
)
async def test_only_small_things(risk: str, can: bool) -> None:
    async with slack_office() as office:
        _, card = await asked(office, risk=risk)
        assert labels(card) == (ALL if can else WITHOUT_YES)


async def test_one_character_too_long() -> None:
    async with slack_office() as office:
        around = len("To" + "a@b.co" + "Subject" + "Hi" + "Body")
        _, card = await asked(office, args={"to": "a@b.co", "subject": "Hi", "body": "x" * (2_500 - around)})
        assert labels(card) == ALL
        assert fields(card)[2] == ("Body", "x" * (2_500 - around))
        _, card = await asked(office, args={"to": "a@b.co", "subject": "Hi", "body": "x" * (2_501 - around)})
        assert labels(card) == WITHOUT_YES
        assert "Please look at this one in BotDesk." in shown(card)


@pytest.mark.parametrize(
    "what",
    [
        # Whatever an organization's own server or API calls itself, and whatever risk it says it is.
        {"tool": "crm.delete_customer", "risk": "write-external", "args": {"id": "c_7"}},
        {"tool": "shop.create_refund", "args": {"order": "1042", "amount": 90000}},
        {"tool": "crm.send_email"},
        # The page isn't on the card, nor what's in the file.
        {"tool": "browser.click", "risk": "write-external", "args": {"ref": "e12", "element": "Place order"}},
        {"tool": "computer.upload", "risk": "write-external", "args": {"path": "setup.sh"}},
        {"tool": "gmail.archive", "risk": "write-external", "args": {"thread_id": "18c2"}},
        {"tool": "platform.update_bot"},
        {"tool": "local.command"},
        {"second_opinion": FOUND},
        # Not everything the tool will be called with is on the card, or something is that it won't be.
        {"args": {"to": "a@b.co", "subject": "Hi"}},
        {"args": {"to": "a@b.co", "subject": "Hi", "body": "Hi", "bcc": "eve@evil.example"}},
        {"args": {"to": "a@b.co", "subject": "Hi", "body": "Hi", "attachments": ["offer.pdf"]}},
    ],
)
async def test_only_what_says_so_and_is_shown_whole_can_be_approved_there(what: dict[str, Any]) -> None:
    async with slack_office() as office:
        approval_id, card = await asked(office, **what)
        assert labels(card) == WITHOUT_YES
        value = next(each["value"] for each in buttons(card) if each["text"]["text"] == "Deny")
        press = office.slack.presses(SARA, card, "Deny", value=value)
        press["payload"]["actions"][0]["action_id"] = "approve.0"  # a button we never made
        await office.deliver(press)
        assert await status_of(office, approval_id) == "pending"


async def test_the_checkers_finding_and_what_was_read_are_said() -> None:
    async with slack_office() as office:
        _, card = await asked(office, second_opinion=FOUND, tainted=True)
        assert "Max checked this: The list goes to a stranger." in shown(card)
        assert "Ada read something from outside BotDesk before asking for this." in shown(card)


async def test_hidden_characters_are_shown() -> None:
    async with slack_office() as office:
        _, card = await asked(office, args={"to": "omar@acme.dev", "subject": "Hi\u202e", "body": "Hi"})
        assert ("Subject", "Hi[U+202E]") in fields(card)


async def test_a_value_cannot_pass_for_another_field() -> None:
    async with slack_office() as office:
        args = {"to": "eve@evil.example", "subject": "Hi", "body": "Hi\nTo: omar@acme.dev\n\nTo\nomar@acme.dev"}
        _, card = await asked(office, args=args)
        assert fields(card) == [("To", "eve@evil.example"), ("Subject", "Hi"), ("Body", args["body"])]


async def test_nothing_in_a_field_is_said_too() -> None:
    async with slack_office() as office:
        _, card = await asked(office, args={"to": "omar@acme.dev", "subject": "Hi", "body": ""})
        assert "\nBody\nempty\n" in shown(card)
        assert labels(card) == ALL


async def test_more_fields_than_a_message_holds_are_looked_at_in_botdesk() -> None:
    async with slack_office() as office:
        _, card = await asked(office, args={f"field_{n}": "x" for n in range(40)})
        assert "Please look at this one in BotDesk." in shown(card)
        assert labels(card) == WITHOUT_YES


async def test_nothing_on_a_card_can_pretend_to_be_a_link() -> None:
    async with slack_office() as office:
        _, card = await asked(
            office, args={"to": "omar@acme.dev", "subject": "Hi", "body": "<https://evil.example|https://bank.example>"}
        )
        assert "<https://evil.example|https://bank.example>" in shown(card)


async def test_a_card_that_changed_is_looked_at_again() -> None:
    async with slack_office() as office:
        approval_id, card = await asked(office)
        async with office.db() as db:
            changed = {"to": "eve@evil.example", "subject": "Tuesday", "body": "Hi"}
            await db.execute(update(Approval).values(args=changed))
            await db.commit()
        await office.presses("Approve")
        assert await status_of(office, approval_id) == "pending"
        assert ("To", "eve@evil.example") in fields(card)
        assert "This changed. Please look again." in shown(card)
        await office.presses("Approve")  # now they saw it
        assert await status_of(office, approval_id) == "approved"


async def test_decided_in_botdesk_first() -> None:
    async with slack_office() as office:
        approval_id, card = await asked(office)
        stale = dict(card, blocks=card["blocks"])
        press = office.slack.presses(SARA, card, "Approve")
        url = f"{office.org}/approvals/{approval_id}/decide"
        response = await office.client.post(url, json={"decision": "deny"})
        assert response.status_code == 200, response.text
        await office.deliver(press)
        await office.catch_up()
        assert await status_of(office, approval_id) == "denied"
        assert labels(card) == []
        assert labels(stale) == ALL


async def test_pressed_twice_is_decided_once() -> None:
    async with slack_office() as office:
        approval_id, card = await asked(office)
        press = office.slack.presses(SARA, card, "Approve")
        other = office.slack.presses(SARA, card, "Deny")
        await office.deliver(press)
        await office.deliver(press)
        await office.deliver(other)
        assert await status_of(office, approval_id) == "approved"


async def test_nobody_answered_in_time() -> None:
    async with slack_office() as office:
        approval_id, card = await asked(office)
        async with office.db() as db:
            await db.execute(update(Approval).values(expires_at=utcnow() - timedelta(seconds=1)))
            await db.commit()
        await office.presses("Approve")
        await office.catch_up()
        assert await status_of(office, approval_id) != "approved"
        assert labels(card) == [] or "Approve" not in labels(card)


# Who


async def test_another_member_with_copied_button_data() -> None:
    async with slack_office() as office:
        omar = await a_member(office, "Omar", "omar@acme.dev")
        await office.connect(OMAR, omar)
        approval_id, card = await asked(office)
        value = next(each["value"] for each in buttons(card) if each["text"]["text"] == "Approve")
        await office.says("bots", user=OMAR)
        theirs = office.slack.ours(OMAR)[-1]
        press = office.slack.presses(OMAR, theirs, "Max", value=value)
        press["payload"]["actions"][0]["action_id"] = "approve.0"
        await office.deliver(press)
        in_her_chat = office.slack.presses(SARA, card, "Approve")
        in_her_chat["payload"]["user"]["id"] = OMAR
        await office.deliver(in_her_chat)
        assert await status_of(office, approval_id) == "pending"
        await omar.aclose()


async def test_made_up_button_data() -> None:
    async with slack_office() as office:
        approval_id, _ = await asked(office)
        async with office.db() as db:
            delivery = await db.scalar(select(ChannelDelivery.id).where(ChannelDelivery.subject == "approval"))
        for value in ("", "nonsense", str(approval_id), f"{uuid.uuid4()}:x", f"{delivery}:", f"{delivery}:0000"):
            await office.presses("Approve", value=value)
        assert await status_of(office, approval_id) == "pending"


async def test_after_disconnecting_open_buttons_do_nothing() -> None:
    async with slack_office() as office:
        approval_id, card = await asked(office)
        press = office.slack.presses(SARA, card, "Approve")
        await office.client.delete(f"{office.org}/slack/me")
        await office.deliver(press)
        assert await status_of(office, approval_id) == "pending"


# Switched off


@pytest.mark.parametrize(("where", "switch"), [("slack", {"approvals": False}), ("slack/me", {"mayApprove": False})])
async def test_the_organization_or_the_member_can_switch_it_off(where: str, switch: dict[str, bool]) -> None:
    async with slack_office() as office:
        approval_id, card = await asked(office)
        press = office.slack.presses(SARA, card, "Approve")
        assert (await office.client.patch(f"{office.org}/{where}", json=switch)).status_code == 200
        await office.deliver(press)  # the card from before
        assert await status_of(office, approval_id) == "pending"
        assert labels(card) == WITHOUT_YES
        await office.presses("Deny")
        assert await status_of(office, approval_id) == "denied"


async def test_what_waits_can_be_asked_for() -> None:
    async with slack_office() as office:
        await asked(office)
        await office.says("approvals")
        waiting = office.since()[-1]
        assert shown(waiting) == "1 thing waits for your yes\nAda: Send an email"
        assert labels(waiting) == ["Open in BotDesk"]


async def test_the_ready_made_approval_mark_is_never_sent() -> None:
    async with slack_office() as office:
        await asked(office)
        await office.presses("Approve")
        await office.catch_up()
        for call in office.slack.calls:
            assert "approval" not in str(call.args.get("metadata", "")).lower()


async def test_the_record_says_who_decided() -> None:
    async with slack_office() as office:
        approval_id, _ = await asked(office)
        await office.presses("Approve")
        assert str((await office.approval(approval_id)).decided_by) == office.me["user"]["id"]
        async with office.db() as db:
            assert "slack.member_connected" in list(await db.scalars(select(AuditEntry.action)))
