"""Approval reminders: an approval still waiting `APPROVAL_REMINDER_HOURS` after it was asked is emailed,
once, to the person the run acts for (else the owners and admins), with a link to Approvals."""

from datetime import timedelta

from sqlalchemy import select, update

from src.core.database import utcnow
from src.jobs import tasks
from src.jobs.queue import JobEnv
from src.models import Approval, Membership, Run, User
from tests.conftest import TEST_SETTINGS, FakeEmailSender
from tests.tools import test_approval_rules
from tests.tools.test_approval_rules import EMAIL, Desk

desk = test_approval_rules.desk  # the same fixture: a run with approvals to ask


async def _remind(desk: Desk, outbox: FakeEmailSender, *, hours: int = 4) -> None:
    """The `remind_approvals` job, as the worker runs it."""
    settings = TEST_SETTINGS.model_copy(update={"approval_reminder_hours": hours})
    env = JobEnv(
        runs=desk.runs,
        queue=desk.runs.queue,
        sessionmaker=desk.runs.sessionmaker,
        settings=settings,
        emails=lambda: outbox,
    )
    await tasks.remind_approvals(env, 0)


async def _asked_hours_ago(desk: Desk, hours: float) -> None:
    async with desk.runs.sessionmaker() as db:
        await db.execute(update(Approval).values(created_at=utcnow() - timedelta(hours=hours)))
        await db.commit()


async def test_an_approval_still_waiting_is_emailed_once_to_whoever_asked(desk: Desk) -> None:
    outbox = FakeEmailSender()
    await desk.ask("demo.send_email", EMAIL)

    await _remind(desk, outbox)
    assert outbox.sent == []  # just asked

    await _asked_hours_ago(desk, 5)
    await _remind(desk, outbox)
    (sent,) = outbox.sent
    assert sent.to_email == "ali@acme.dev"
    assert sent.subject == "Scout is waiting for your OK: Send an email"
    assert "If nobody answers in 1 hour, it counts as no." in sent.text  # it expires an hour after it was asked
    assert sent.link == "http://localhost:3000/approvals"

    await _remind(desk, outbox)
    assert len(outbox.sent) == 1  # once


async def test_decided_or_expired_approvals_are_not_reminded(desk: Desk) -> None:
    outbox = FakeEmailSender()
    decided = await desk.ask("demo.send_email", EMAIL)
    assert (await desk.decide(decided, {"decision": "deny"})).status_code == 200
    expired = await desk.ask("demo.send_email", {**EMAIL, "subject": "Late"})
    await _asked_hours_ago(desk, 5)
    assert expired.approval is not None
    async with desk.runs.sessionmaker() as db:
        await db.execute(
            update(Approval)
            .where(Approval.id == expired.approval.id)
            .values(expires_at=utcnow() - timedelta(minutes=1))
        )
        await db.commit()

    await _remind(desk, outbox)
    assert outbox.sent == []


async def test_only_people_who_can_decide_it_are_reminded(desk: Desk) -> None:
    """A run nobody asked for in person (or whose asker left): the others in its chat. Never an admin who
    isn't in the chat: they couldn't open it, and its details are the chat's."""
    outbox = FakeEmailSender()
    sara = await _invite_member(desk)
    await desk.ask("demo.send_email", EMAIL)
    await _asked_hours_ago(desk, 5)
    async with desk.runs.sessionmaker() as db:
        await db.execute(update(Run).values(requester_id=None))
        await db.commit()
    await _remind(desk, outbox)
    assert [m.to_email for m in outbox.sent] == ["ali@acme.dev"]  # in the chat; Sara, an admin, isn't
    assert sara not in [m.to_email for m in outbox.sent]


async def _invite_member(desk: Desk) -> str:
    """Sara joins as an admin, not in Ali's DM (straight into the database: the invite flow has its own tests)."""
    async with desk.runs.sessionmaker() as db:
        org_id = await db.scalar(select(Membership.org_id))
        sara = User(name="Sara", email="sara@acme.dev", handle="sara", password_hash="not-used")
        db.add(sara)
        await db.flush()
        db.add(Membership(org_id=org_id, user_id=sara.id, role="admin"))
        await db.commit()
    return "sara@acme.dev"


async def test_reminders_can_be_turned_off(desk: Desk) -> None:
    outbox = FakeEmailSender()
    await desk.ask("demo.send_email", EMAIL)
    await _asked_hours_ago(desk, 50)
    await _remind(desk, outbox, hours=0)
    assert outbox.sent == []


def test_the_email_shows_hidden_characters_as_the_approval_card_does() -> None:
    """A bot can't make the email read differently from what will run (a right-to-left override)."""
    from src.emails.templates import approval_reminder_email

    subject, html, text = approval_reminder_email(
        bot_name="Scout", title="Send " + "x" * 200, summary="Pay \u202eevil", hours_left=2, url="http://x/approvals"
    )
    assert "[U+202E]" in text and "\u202e" not in text and "\u202e" not in html
    assert len(subject) < 130
