"""The away report as a daily email: off until the member asks for it and proves that the address is theirs,
sent at their time only when something happened, once, and stopped with one click."""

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
from src.services.email_service import BrevoEmailSender, EmailError, EmailMessage, EmailSender
from tests.away.conftest import HOUR, Team
from tests.conftest import TEST_SETTINGS, FakeEmailSender

SENT = ("gmail.send", "external-send", "succeeded")
WITH_EMAIL = TEST_SETTINGS.model_copy(
    update={"brevo_api_key": SecretStr("test-brevo-key-not-real-1234"), "email_from_address": "hello@botdesk.test"}
)


async def _worker(team: Team, outbox: EmailSender, *, sends_email: bool = True) -> None:
    """The `send_away_emails` job, as the worker runs it."""
    runs = team.app.state.runs
    settings = WITH_EMAIL if sends_email else TEST_SETTINGS
    env = JobEnv(runs=runs, queue=runs.queue, sessionmaker=runs.sessionmaker, settings=settings, emails=lambda: outbox)
    await tasks.send_away_emails(env, 0)


async def _due_now(team: Team) -> None:
    """Ali's email is on, its address confirmed, and its time came ten minutes ago."""
    slot = utcnow() - timedelta(minutes=10)
    await team.member(
        team.ali,
        daily_email_minute=slot.hour * 60 + slot.minute,
        daily_email_handled_at=slot - timedelta(days=1),
        daily_email_address="ali@acme.dev",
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
    # Someone in several organizations knows which one this is about, and lands in it.
    assert "In Ali's team" in sent.text
    assert sent.link == f"http://localhost:3000/home?org={team.org_id}"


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
    await team.member(team.sara, daily_email_minute=slot.hour * 60 + slot.minute, daily_email_address="sara@acme.dev")
    removed = await team.client.delete(f"/api/v1/orgs/{team.org_id}/members/{team.sara}")
    assert removed.status_code in (200, 204), removed.text
    await _worker(team, outbox)
    assert outbox.sent == []


async def test_it_is_off_by_default_and_only_offered_when_the_server_sends_email(team: Team) -> None:
    email = (await team.client.get(f"{team.url}/email")).json()
    assert email == {"available": False, "minute": None, "confirmed": False}
    refused = await team.client.put(f"{team.url}/email", json={"minute": 300})
    assert refused.status_code == 409
    assert "can't send email" in refused.json()["detail"]


async def test_a_member_switches_their_own_email_on_and_off(team: Team) -> None:
    await _allow_email(team)
    on = await team.client.put(f"{team.url}/email", json={"minute": 300})
    assert on.json() == {"available": True, "minute": 300, "confirmed": False}
    assert (await team.report())["dailyEmail"] == {"available": True, "minute": 300, "confirmed": False}
    await team.sign_in("sara@acme.dev")
    assert (await team.report())["dailyEmail"]["minute"] is None  # hers stays off

    await team.sign_in("ali@acme.dev")
    off = await team.client.put(f"{team.url}/email", json={"minute": None})
    assert off.json()["minute"] is None
    assert (await team.client.put(f"{team.url}/email", json={"minute": 1440})).status_code == 422


async def test_nothing_is_sent_to_an_address_until_its_owner_opens_the_link(
    team: Team, outbox: FakeEmailSender
) -> None:
    """Anyone can sign up with somebody else's address: switching it on must not send them work every day."""
    await _allow_email(team)
    await team.run("Send the invoices", tools=[SENT])
    await _due_now(team)
    minute = (await team.client.get(f"{team.url}/email")).json()["minute"]
    await team.member(team.ali, daily_email_minute=None, daily_email_address=None)

    await team.client.put(f"{team.url}/email", json={"minute": minute})
    await team.member(team.ali, daily_email_handled_at=utcnow() - timedelta(days=1))
    await _worker(team, outbox)
    (asked,) = outbox.sent
    assert (asked.to_email, asked.subject) == ("ali@acme.dev", "Confirm your daily email from BotDesk")
    assert "s team" not in asked.html + asked.text  # nothing anyone typed goes to an address nobody confirmed

    team.client.cookies.clear()
    assert asked.link is not None
    token = asked.link.removeprefix("http://localhost:3000/confirm-daily-email/")
    for _ in range(2):  # a second click is fine
        assert (await team.client.post(f"/api/v1/away/confirm/{token}")).status_code == 204
    await _worker(team, outbox)

    assert [sent.subject for sent in outbox.sent[1:]] == ["While you were away: 1 done"]
    await team.sign_in("ali@acme.dev")
    assert (await team.client.get(f"{team.url}/email")).json()["confirmed"] is True


async def test_a_confirmed_address_is_not_asked_again_and_only_a_few_links_go_out(
    team: Team, outbox: FakeEmailSender
) -> None:
    await _allow_email(team)

    async def switch(minute: int | None) -> int:
        return (await team.client.put(f"{team.url}/email", json={"minute": minute})).status_code

    for _ in range(3):
        assert (await switch(300), await switch(480), await switch(None)) == (200, 200, 200)
    assert len(outbox.sent) == 3  # another time isn't another link
    assert await switch(300) == 429
    assert (await team.client.get(f"{team.url}/email")).json()["minute"] is None

    await team.member(team.ali, daily_email_address="ali@acme.dev")
    assert await switch(300) == 200
    assert len(outbox.sent) == 3


async def test_a_confirm_link_works_only_for_its_address_and_for_a_week(team: Team) -> None:
    asked = away_email.Confirmation(org_id=team.org_id, user_id=team.ali, address="someone@else.dev")
    now = utcnow()
    mine = away_email.Confirmation(org_id=team.org_id, user_id=team.ali, address="ali@acme.dev")
    links = [
        away_email.confirm_token(TEST_SETTINGS, asked, now),
        away_email.confirm_token(TEST_SETTINGS, mine, now - timedelta(days=8)),
        away_email.unsubscribe_token(TEST_SETTINGS, org_id=team.org_id, user_id=team.ali),
        "made-up",
    ]
    for token in links:
        refused = await team.client.post(f"/api/v1/away/confirm/{token}")
        assert (refused.status_code, "doesn't work any more" in refused.json()["detail"]) == (404, True)
    assert (await team.client.get(f"{team.url}/email")).json()["confirmed"] is False


async def test_nothing_falls_between_two_emails(team: Team, outbox: FakeEmailSender) -> None:
    """A worker that was late, or a time moved later: the next email starts where the last one ended."""
    await team.run("Send the invoices", tools=[SENT], ago=timedelta(hours=25))
    await _due_now(team)
    await team.member(team.ali, daily_email_covered_until=utcnow() - timedelta(hours=26))

    await _worker(team, outbox)
    await _due_now(team)
    await _worker(team, outbox)

    assert [sent.subject for sent in outbox.sent] == ["While you were away: 1 done"]


async def test_an_email_that_could_not_be_sent_is_covered_by_the_next(team: Team, outbox: FakeEmailSender) -> None:
    await team.run("Send the invoices", tools=[SENT], ago=timedelta(hours=20))
    before = utcnow() - timedelta(hours=26)
    await _due_now(team)
    await team.member(team.ali, daily_email_covered_until=before)

    class Down:
        async def send(self, message: EmailMessage) -> None:
            raise EmailError("Down.")

    await _worker(team, Down())
    await _worker(team, outbox)
    assert outbox.sent == []  # not tried again today
    await _due_now(team)
    await _worker(team, outbox)
    assert len(outbox.sent) == 1


async def test_the_email_keeps_answers_apart_and_says_what_did_not_happen(team: Team, outbox: FakeEmailSender) -> None:
    await team.run("What's new?")
    partly = await team.run("Send the invoices", tools=[SENT, SENT])
    other = {"args_hash": "b" * 64}
    await team.add(team.call(partly, "gmail.send", "external-send", "failed", at=utcnow(), **other))
    await team.run("Send the offers", tools=[SENT], status="failed", error="The provider is down.")
    await _due_now(team)

    await _worker(team, outbox)

    text = outbox.sent[0].text
    assert "Answered\n- What's new? (Scout)" in text
    assert "Scout: 1 email wasn't sent. Sent 2 emails" in text
    assert "Scout: The provider is down. Before that: Sent an email" in text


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
