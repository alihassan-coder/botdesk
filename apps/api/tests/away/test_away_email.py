"""The away report as a daily email: off until the member asks for it, sent at their time only when
something happened, once, and stopped with one click."""

from datetime import timedelta

import httpx
import pytest
from pydantic import SecretStr

from src.core.database import utcnow
from src.jobs import tasks
from src.jobs.queue import JobEnv
from src.models import Membership
from src.schemas.away import AwayCounts
from src.services import away_email, away_service
from src.services.email_service import BrevoEmailSender, EmailMessage
from tests.away.conftest import HOUR, Team
from tests.conftest import TEST_SETTINGS, FakeEmailSender

SENT = ("gmail.send", "external-send", "succeeded")
WITH_EMAIL = TEST_SETTINGS.model_copy(
    update={"brevo_api_key": SecretStr("test-brevo-key-not-real-1234"), "email_from_address": "hello@botdesk.test"}
)


async def _worker(team: Team, outbox: FakeEmailSender, *, sends_email: bool = True) -> None:
    """The `send_away_emails` job, as the worker runs it."""
    runs = team.app.state.runs
    settings = WITH_EMAIL if sends_email else TEST_SETTINGS
    env = JobEnv(runs=runs, queue=runs.queue, sessionmaker=runs.sessionmaker, settings=settings, emails=lambda: outbox)
    await tasks.send_away_emails(env, 0)


async def _due_now(team: Team) -> None:
    """Ali's email is on, and its time came ten minutes ago."""
    slot = utcnow() - timedelta(minutes=10)
    await team.member(
        team.ali, daily_email_minute=slot.hour * 60 + slot.minute, daily_email_handled_at=slot - timedelta(days=1)
    )


async def _allow_email(team: Team) -> None:
    team.app.state.settings = WITH_EMAIL


async def test_the_email_says_what_happened_and_goes_once(team: Team, outbox: FakeEmailSender) -> None:
    await team.run("Send the <b>invoices</b>", tools=[SENT, SENT])
    await team.run("Post the update", status="failed", error="The provider is down.")
    await _due_now(team)

    await _worker(team, outbox)
    await _worker(team, outbox)

    (sent,) = outbox.sent
    assert (sent.to_email, sent.subject) == ("ali@acme.dev", "While you were away: 1 done, 1 didn't work")
    assert "Scout: Sent 2 emails" in sent.text
    assert "Scout: The provider is down." in sent.text
    assert "Send the &lt;b&gt;invoices&lt;/b&gt;" in sent.html  # typed text is never markup
    assert sent.link == "http://localhost:3000/home"


async def test_no_email_when_nothing_happened_or_it_is_off_or_the_server_has_none(
    team: Team, outbox: FakeEmailSender
) -> None:
    await _due_now(team)
    await _worker(team, outbox)  # nothing happened
    await team.run("Send the invoices", tools=[SENT], ago=timedelta())
    await _worker(team, outbox)  # today's was already taken care of
    await _due_now(team)
    await _worker(team, outbox, sends_email=False)
    await team.member(team.ali, daily_email_minute=None)
    await _worker(team, outbox)
    assert outbox.sent == []


async def test_a_new_question_is_worth_an_email_but_one_that_already_waited_is_not(
    team: Team, outbox: FakeEmailSender
) -> None:
    waiting = await team.run("Write to Sara", status="waiting_approval")
    await _due_now(team)
    await team.approval(waiting, team.alis_chat)
    await _worker(team, outbox)
    assert [sent.subject for sent in outbox.sent] == ["While you were away: 1 needs you"]

    await _due_now(team)
    await team.member(team.ali, last_seen_at=utcnow())
    await _worker(team, outbox)
    assert len(outbox.sent) == 1


async def test_what_the_member_already_saw_is_not_emailed(team: Team, outbox: FakeEmailSender) -> None:
    await team.run("Send the invoices", tools=[SENT], ago=2 * HOUR)
    await _due_now(team)
    await team.member(team.ali, last_seen_at=utcnow() - HOUR)
    await _worker(team, outbox)
    assert outbox.sent == []


async def test_a_member_who_left_gets_no_email(team: Team, outbox: FakeEmailSender) -> None:
    await team.run("Mine", by=team.sara, tools=[SENT])
    slot = utcnow() - timedelta(minutes=10)
    await team.member(team.sara, daily_email_minute=slot.hour * 60 + slot.minute, daily_email_handled_at=None)
    removed = await team.client.delete(f"/api/v1/orgs/{team.org_id}/members/{team.sara}")
    assert removed.status_code in (200, 204), removed.text
    await _worker(team, outbox)
    assert outbox.sent == []


async def test_it_is_off_by_default_and_only_offered_when_the_server_sends_email(team: Team) -> None:
    assert (await team.client.get(f"{team.url}/email")).json() == {"available": False, "minute": None}
    refused = await team.client.put(f"{team.url}/email", json={"minute": 300})
    assert refused.status_code == 409
    assert "can't send email" in refused.json()["detail"]


async def test_a_member_switches_their_own_email_on_and_off(team: Team) -> None:
    await _allow_email(team)
    on = await team.client.put(f"{team.url}/email", json={"minute": 300})
    assert on.json() == {"available": True, "minute": 300}
    assert (await team.report())["dailyEmail"] == {"available": True, "minute": 300}
    await team.sign_in("sara@acme.dev")
    assert (await team.report())["dailyEmail"]["minute"] is None  # hers stays off

    await team.sign_in("ali@acme.dev")
    off = await team.client.put(f"{team.url}/email", json={"minute": None})
    assert off.json()["minute"] is None
    assert (await team.client.put(f"{team.url}/email", json={"minute": 1440})).status_code == 422


async def test_the_link_in_the_email_stops_it_without_signing_in(team: Team, outbox: FakeEmailSender) -> None:
    await team.run("Send the invoices", tools=[SENT])
    await _due_now(team)
    await _worker(team, outbox)
    (sent,) = outbox.sent
    link = sent.headers["List-Unsubscribe"].strip("<>")
    token = link.rsplit("/", 1)[1]
    assert link == f"http://localhost:8000/api/v1/away/unsubscribe/{token}"
    assert sent.headers["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    assert f"http://localhost:3000/unsubscribe/{token}" in sent.text

    team.client.cookies.clear()
    path = httpx.URL(link).path
    # As a mail app's own button does it (RFC 8058), from its own site.
    form, origin = {"List-Unsubscribe": "One-Click"}, {"Origin": "https://mail.example.com"}
    for _ in range(2):  # a second click is fine
        assert (await team.client.post(path, data=form, headers=origin)).status_code == 204

    await team.sign_in("ali@acme.dev")
    assert (await team.client.get(f"{team.url}/email")).json()["minute"] is None


async def test_a_made_up_link_stops_nothing(team: Team) -> None:
    await _due_now(team)
    response = await team.client.post("/api/v1/away/unsubscribe/made-up")
    assert response.status_code == 404
    assert (await team.client.get(f"{team.url}/email")).json()["minute"] is not None


def test_a_new_time_starts_with_its_next_slot() -> None:
    now = utcnow().replace(hour=9, minute=0)
    member = Membership(daily_email_minute=None)
    away_service.set_daily_email(member, 8 * 60, now)
    assert member.daily_email_handled_at == now  # today's 08:00 is past: tomorrow is the first


def test_a_slot_missed_by_a_few_hours_is_dropped() -> None:
    now = utcnow().replace(hour=9, minute=0)
    assert away_service.last_slot(10 * 60, now) == now.replace(hour=10, second=0, microsecond=0) - timedelta(days=1)
    assert away_service._is_due(8 * 60, None, now)
    assert not away_service._is_due(5 * 60, None, now)


@pytest.mark.parametrize(
    ("counts", "says"),
    [
        ({"done": 4, "needs_you": 1}, "4 done, 1 needs you"),
        ({"answered": 2, "failed": 1, "needs_you": 3}, "2 answered, 1 didn't work, 3 need you"),
    ],
)
def test_the_headline_leaves_out_what_there_is_none_of(counts: dict[str, int], says: str) -> None:
    none = {"done": 0, "answered": 0, "needs_you": 0, "failed": 0}
    assert away_email.headline(AwayCounts(**none | counts)) == f"While you were away: {says}"


def test_extra_headers_reach_the_email_provider_only_when_there_are_some() -> None:
    key = SecretStr("test-brevo-key-not-real-1234")
    sender = BrevoEmailSender(httpx.AsyncClient(), api_key=key, from_address="hello@botdesk.test", from_name="BotDesk")
    plain = EmailMessage.build(("Hi", "<p>Hi</p>", "Hi"), to_email="ali@acme.dev")
    stoppable = EmailMessage.build(("Hi", "<p>Hi</p>", "Hi"), to_email="ali@acme.dev", headers={"X-Test": "1"})
    assert "headers" not in sender.payload(plain)
    assert sender.payload(stoppable)["headers"] == {"X-Test": "1"}
