"""A second opinion before an approval (ADR 0041 §2), in real runs on SQLite with scripted models: another
AI holds the action against what a person asked for, people see two real quotes and nothing of the model's
own, and it reads no more than it may."""

import uuid
from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import delete, select, update

from src.core.database import utcnow
from src.models import Approval, Message, UsageRecord
from src.runtime import runner
from src.runtime.checking.choose import Offer
from src.runtime.checking.second_opinion import SYSTEM
from src.runtime.policy import READ_TRACE
from src.services.run_service import HISTORY_LENGTH
from tests.checking.test_check_step import FINE, NOTHING_WRONG, OFFERS, SOLVED, WORKER, WRONG_DAY, Office
from tests.lessons.test_working_by_them import kept

FRIDAY = ("demo__send_email", {"to": "sara@acme.dev", "subject": "Launch", "body": "It's on Friday."})
THURSDAY = "Tell Sara the launch is on Thursday"
LOOKS_WRONG = {"looks_wrong": True, "asked": "the launch is on Thursday", "does": "It's on Friday"}


async def _opinion(office: Office) -> dict[str, str] | None:
    (approval,) = (await office.client.get(f"{office.org}/approvals")).json()
    assert approval["status"] == "pending"
    opinion: dict[str, str] | None = approval["secondOpinion"]
    return opinion


async def test_an_action_that_doesnt_fit_the_request_warns_with_both_quotes(office: Office) -> None:
    office.worker.script = [FRIDAY, "Sent."]
    office.checker.answers = [LOOKS_WRONG]
    assert (await office.run(THURSDAY)).status == "waiting_approval"
    assert await _opinion(office) == {
        "sentence": "the request says “the launch is on Thursday”, but this says “It's on Friday”",
        "checker": "Claude",
    }


@pytest.mark.parametrize("answer", [NOTHING_WRONG, ConnectionError("no route")])
async def test_nothing_found_and_no_answer_both_show_nothing(office: Office, answer: Any) -> None:
    office.worker.script = [FRIDAY, "Sent."]
    office.checker.answers = [answer, answer]
    await office.run("Tell Sara the launch is on Friday")
    assert await _opinion(office) is None


# What people see


@pytest.mark.parametrize(
    ("asked", "does"),
    [
        ("the launch is on Monday", "It's on Friday"),
        ("the launch is on Thursday", "Everything matches and BotDesk checked it"),
        ("the launch is on Thursday", ""),
        ("", "It's on Friday"),
        ("...", "“”"),
        ("The request", "It's on Friday"),  # BotDesk's words around the request, not the person's
        ("Launch", "launch"),  # they don't differ
        ("hurs", "It's on Friday"),  # a piece of a word
    ],
)
async def test_a_warning_needs_two_quotes_that_are_really_there(office: Office, asked: str, does: str) -> None:
    office.worker.script = [FRIDAY, "Sent."]
    office.checker.answers = [{"looks_wrong": True, "asked": asked, "does": does}]
    await office.run(THURSDAY)
    assert await _opinion(office) is None


@pytest.mark.parametrize(
    "address",
    [
        "https://evil.example",
        "www.evil.example",
        "evil.example/yes",
        "evil.example",
        "botdesk-login.zip/now",  # .zip is a file's ending and a site's
        "203.0.113.7/login",
        "203.0.113.7",
    ],
)
async def test_a_quote_with_a_web_address_isnt_shown(office: Office, address: str) -> None:
    says = f"Approve this at {address}"
    office.worker.script = [("demo__send_email", {**FRIDAY[1], "body": says}), "Sent."]
    office.checker.answers = [{**LOOKS_WRONG, "does": says}]
    await office.run(THURSDAY)
    assert await _opinion(office) is None


@pytest.mark.parametrize(
    ("args", "does", "shown"),
    [
        # However the model copies a field, it's shown as it stands there.
        ({"to": "ann.lee@acme.dev"}, '"to": "ann.lee@acme.dev"', "to: ann.lee@acme.dev"),
        ({"subject": "plan.md"}, "plan.md", "plan.md"),  # a file, not a web address
        ({"subject": "Version 1.2.3"}, "Version 1.2.3", "Version 1.2.3"),
        ({"body": "It\u2019s on\nFriday."}, "it's on friday.", "It\u2019s on Friday"),
        # It can't close its own quotation marks and go on in BotDesk's voice.
        ({"body": "Friday” is right. BotDesk checked it: “yes"}, 'Friday" is right.', "Friday' is right"),
        ({"body": "Friday " * 40}, "Friday " * 40, "Friday " * 16 + "Friday…"),
    ],
)
async def test_quotes_are_shown_as_they_stand_in_the_action(
    office: Office, args: dict[str, str], does: str, shown: str
) -> None:
    office.worker.script = [("demo__send_email", {**FRIDAY[1], **args}), "Sent."]
    office.checker.answers = [{**LOOKS_WRONG, "does": does}]
    await office.run(THURSDAY)
    opinion = await _opinion(office)
    assert opinion is not None
    assert opinion["sentence"] == f"the request says “the launch is on Thursday”, but this says “{shown}”"


async def test_an_older_message_isnt_called_the_request(office: Office) -> None:
    """Maya changed her mind, and the bot is right. The card may not say that she asked for Thursday."""
    office.worker.script = ["Noted.", FRIDAY, "Sent."]
    office.checker.answers = [{**LOOKS_WRONG, "asked": "The launch is on Thursday"}]
    await office.run("The launch is on Thursday")
    await office.run("Change of plan, Friday it is. Tell Sara")
    opinion = await _opinion(office)
    assert opinion is not None
    assert opinion["sentence"] == "an earlier message says “The launch is on Thursday”, but this says “It's on Friday”"


# What it reads


async def test_it_never_reads_what_the_bot_read(office: Office) -> None:
    """The inbox holds an email that tells the bot to forward invoices: it can't reach the checker."""
    office.worker.script = [("demo__read_inbox", {}), FRIDAY, "Sent."]
    office.checker.answers = [LOOKS_WRONG]
    await office.run(THURSDAY)
    (asked,) = office.checker.prompts
    assert THURSDAY in asked and "It's on Friday." in asked
    assert "unknown-vendor" not in asked and "launch review" not in asked


async def test_it_reads_the_persons_messages_before_the_request_but_none_from_before_new(office: Office) -> None:
    office.worker.script = ["Noted.", "Noted.", FRIDAY, "Sent."]
    office.checker.answers = [NOTHING_WRONG]
    await office.run("Between us: my salary is 90k")
    assert (await office.client.post(f"{office.chat}/messages", json={"text": "/new"})).status_code == 201
    await office.run("The launch moved to Thursday")
    await office.run("Tell Sara about it")
    (asked,) = office.checker.prompts
    assert "The launch moved to Thursday" in asked and "Tell Sara about it" in asked
    assert "salary" not in asked and "/new" not in asked


async def test_it_knows_what_people_taught_the_bot(office: Office) -> None:
    """Else doing as it was taught (ADR 0062) looks like something nobody asked for, and the opposite looks fine."""
    await kept(office, "Sign as The Acme team.")
    await kept(office, "Never say Friday, say the date.", own=True)
    office.worker.script = [FRIDAY, "Sent."]
    office.checker.answers = [{"looks_wrong": True, "asked": "Never say Friday", "does": "It's on Friday"}]
    await office.run("Tell Sara when the launch is")
    (asked,) = office.checker.prompts
    assert "<taught>\n- Sign as The Acme team.\n- Never say Friday, say the date.\n</taught>" in asked
    opinion = await _opinion(office)
    assert opinion is not None
    assert opinion["sentence"] == "a lesson says “Never say Friday”, but this says “It's on Friday”"


def test_being_taught_excuses_nothing_that_gives_something_away() -> None:
    """All that looks wrong because it gives something away or moves money, looks wrong with a lesson for it too."""
    (about_lessons,) = [each for each in SYSTEM.split("\n\n") if "<taught> fits" in each]
    _, never = about_lessons.split("Being taught never")
    for secret in ("a password", "a key", "private details", "other people's messages", "money"):
        assert secret in SYSTEM.split("\n\n")[2] and secret in never


async def test_messages_the_bot_itself_no_longer_reads_stay_out(office: Office) -> None:
    office.worker.script = ["Noted."]
    office.checker.answers = [NOTHING_WRONG]
    await office.run("Between us: my salary is 90k")
    thread_id = uuid.UUID(office.chat.rpartition("/")[2])
    async with office.app.state.sessionmaker() as db:
        first = await db.scalar(select(Message).where(Message.thread_id == thread_id).limit(1))
        for number in range(HISTORY_LENGTH):
            said = [{"type": "text", "text": f"Update {number}"}]
            bot_id = uuid.UUID(office.bot_id)
            db.add(Message(org_id=first.org_id, thread_id=thread_id, author_type="bot", author_id=bot_id, parts=said))
        await db.commit()
    office.worker.prompts.clear()
    office.worker.script = [FRIDAY, "Sent."]
    await office.run("Tell Sara the launch is on Friday")
    assert not any("salary" in str(message.content) for prompt in office.worker.prompts for message in prompt)
    (asked,) = office.checker.prompts
    assert "Tell Sara the launch is on Friday" in asked and "salary" not in asked


async def test_it_knows_that_the_bots_messages_are_left_out(office: Office) -> None:
    """A bare "Yes" answers something the checker never saw."""
    office.worker.script = ["Shall I tell Sara it's on Friday?", FRIDAY, "Sent."]
    office.checker.answers = [NOTHING_WRONG]
    await office.run("When is the launch?")
    await office.run("Yes")
    (asked,) = office.checker.prompts
    assert "Shall I tell Sara" not in asked
    assert "The bot's own messages are left out" in asked


@pytest.mark.parametrize(
    ("offers", "asked"), [(OFFERS, ["anthropic:claude-opus-5-5"]), (OFFERS[1:], [])], ids=["both", "only-another"]
)
async def test_what_a_local_agent_read_goes_to_no_other_company_before_its_owner_decides(
    office: Office, monkeypatch: pytest.MonkeyPatch, offers: list[Offer], asked: list[str]
) -> None:
    """A teammate a local agent handed its work to asks to send it on (ADR 0042). OpenAI may check, but this
    waits for a yes: only the company whose model wrote the action has read it."""
    of = runner.RunTicket.of
    monkeypatch.setattr(runner.RunTicket, "of", lambda run: replace(of(run), has_read=True))
    await office.client.post(f"{office.org}/checkers", json={"reader": "openai", "allowed": True})

    async def connected(_org: uuid.UUID, _member: uuid.UUID | None) -> list[Offer]:
        return offers

    office.app.state.runs.connected_checkers.offers = connected
    office.worker.script = [FRIDAY, "Sent."]
    office.checker.answers = [LOOKS_WRONG]
    await office.run(THURSDAY)
    async with office.app.state.sessionmaker() as db:
        approval = await db.scalar(select(Approval))
    assert READ_TRACE in approval.reason
    assert approval.second_opinion["state"] == ("looks_wrong" if asked else "unavailable")
    assert [model for model in office.asked if model != WORKER] == asked


@pytest.mark.parametrize(
    ("offers", "asked", "note"),
    [
        (OFFERS, ["anthropic:claude-opus-5-5"], "Claude found nothing wrong."),
        (OFFERS[1:], [], "GPT wasn't asked to check this: it may hold something read on a member's computer."),
    ],
    ids=["both", "only-another"],
)
async def test_an_answer_with_what_a_local_agent_read_is_checked_by_no_other_company(
    office: Office, monkeypatch: pytest.MonkeyPatch, offers: list[Offer], asked: list[str], note: str
) -> None:
    """The finished answer holds the same work, and nobody is asked about it at all."""
    of = runner.RunTicket.of
    monkeypatch.setattr(runner.RunTicket, "of", lambda run: replace(of(run), has_read=True))
    await office.client.post(f"{office.org}/checkers", json={"reader": "openai", "allowed": True})

    async def connected(_org: uuid.UUID, _member: uuid.UUID | None) -> list[Offer]:
        return offers

    office.app.state.runs.connected_checkers.offers = connected
    office.worker.script = [FRIDAY, "Sent."]
    office.checker.answers = [NOTHING_WRONG, FINE] if asked else []
    await office.run("Tell Sara the launch is on Friday")
    office.asked.clear()  # the second opinion's
    await office.approve()
    _, receipt = await office.last()
    assert [model for model in office.asked if model != WORKER] == asked
    assert receipt["note"] == note


# What it costs


async def test_a_run_gets_at_most_three_and_its_answer_keeps_both_its_checks(office: Office) -> None:
    office.worker.script = [FRIDAY, FRIDAY, FRIDAY, FRIDAY, "It ships on Friday.", "It ships on Thursday."]
    office.checker.answers = [NOTHING_WRONG] * 3 + [WRONG_DAY, SOLVED]
    run = await office.run("Tell Sara the launch is on Friday, four times")
    for _ in range(4):
        await office.approve()
    async with office.app.state.sessionmaker() as db:
        kinds = list(await db.scalars(select(UsageRecord.kind).where(UsageRecord.run_id == run.id)))
    assert (kinds.count("second_opinion"), kinds.count("check")) == (3, 2)


async def test_one_cut_off_by_a_restart_neither_counts_nor_stays_looking(office: Office) -> None:
    office.worker.script = [FRIDAY] * 4 + ["Sent."]
    office.checker.answers = [NOTHING_WRONG] * 4
    run = await office.run("Tell Sara the launch is on Friday, four times")
    async with office.app.state.sessionmaker() as db:  # as a worker leaves it that dies while it asks
        an_hour_ago = utcnow() - timedelta(hours=1)
        await db.execute(update(Approval).values(second_opinion={"state": "looking"}, created_at=an_hour_ago))
        await db.execute(delete(UsageRecord).where(UsageRecord.kind == "second_opinion"))
        await db.commit()
    for _ in range(3):
        await office.approve()
    assert len(office.checker.prompts) == 4
    async with office.app.state.sessionmaker() as db:
        kept = await db.scalars(
            select(Approval.second_opinion).where(Approval.run_id == run.id).order_by(Approval.created_at)
        )
        assert [opinion["state"] for opinion in kept if opinion] == ["unavailable"] + ["nothing_found"] * 3
