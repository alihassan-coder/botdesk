"""Routines (slice 4), on SQLite: saving them, who may change them, Run now, and the every-minute
`fire_routines` job that starts a run in the creator's DM when one is due. Runs don't start here;
the tests look at the runs and messages a routine leaves behind."""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select, update

from src.jobs.queue import JobEnv
from src.jobs.tasks import fire_routines
from src.models import Bot, Message, Routine, Run, Thread
from src.models.routine import RoutineRun
from src.runtime.runner import RunManager
from src.services import run_service, usage_service
from tests.conftest import PASSWORD, TEST_SETTINGS, FakeProviders, api_client, sign_up

ORGS = "/api/v1/orgs"
DAILY = {"cron": "0 9 * * *", "timezone": "Asia/Karachi"}


@dataclass
class Team:
    app: FastAPI
    client: httpx.AsyncClient
    org_id: str
    ali: str  # the owner
    sara: str  # a member
    bot: str  # Reader's id

    @property
    def url(self) -> str:
        return f"{ORGS}/{self.org_id}/routines"

    @property
    def runs(self) -> RunManager:
        runs: RunManager = self.app.state.runs
        return runs

    async def sign_in(self, email: str) -> None:
        self.client.cookies.clear()
        response = await self.client.post("/api/v1/auth/sign-in", json={"email": email, "password": PASSWORD})
        assert response.status_code == 200, response.text

    async def create(self, **body: Any) -> dict[str, Any]:
        payload = {"botId": self.bot, "name": "Morning digest", "instructions": "Sum up yesterday's chats.", **DAILY}
        response = await self.client.post(self.url, json=payload | body)
        assert response.status_code == 201, response.text
        routine: dict[str, Any] = response.json()
        return routine

    async def make_due(self, routine_id: str, at: datetime) -> None:
        async with self.runs.sessionmaker() as db:
            await db.execute(update(Routine).where(Routine.id == uuid.UUID(routine_id)).values(next_run_at=at))
            await db.commit()

    async def fire(self, now: datetime) -> None:
        runs = self.runs
        env = JobEnv(runs=runs, queue=runs.queue, sessionmaker=runs.sessionmaker, settings=runs.settings)
        await fire_routines(env, timestamp=int(now.timestamp()))

    async def routine_runs(self) -> list[Run]:
        async with self.runs.sessionmaker() as db:
            return list(await db.scalars(select(Run).order_by(Run.created_at)))

    async def get(self, routine_id: str) -> dict[str, Any]:
        found = [r for r in (await self.client.get(self.url)).json() if r["id"] == routine_id]
        assert found, "routine not listed"
        routine: dict[str, Any] = found[0]
        return routine


@pytest.fixture
async def team(providers: FakeProviders) -> AsyncIterator[Team]:
    """Ali owns Acme and hired Reader; Sara joined as a member. Sara is signed in."""
    async with api_client(TEST_SETTINGS, providers) as (app, client):
        ali = await sign_up(client, "Ali", "ali@acme.dev")
        org_id = ali["organizations"][0]["id"]
        bot = (await client.post(f"{ORGS}/{org_id}/bots", json={"name": "Reader"})).json()
        invite = await client.post(f"{ORGS}/{org_id}/invitations", json={"email": "sara@acme.dev", "role": "member"})
        token = invite.json()["inviteUrl"].rsplit("/", 1)[1]
        client.cookies.clear()
        sara = await sign_up(client, "Sara", "sara@acme.dev")
        assert (await client.post("/api/v1/invitations/accept", json={"token": token})).status_code == 200
        yield Team(app, client, org_id, ali["user"]["id"], sara["user"]["id"], bot["id"])


def utc(year: int, month: int, day: int, hour: int, minute: int, second: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, second, tzinfo=UTC)


# Saving routines


async def test_a_member_creates_a_routine_and_it_is_listed_with_its_next_run(team: Team) -> None:
    routine = await team.create()
    assert routine["name"] == "Morning digest"
    assert routine["createdBy"] == team.sara
    assert routine["enabled"] is True
    assert routine["nextRunAt"] is not None
    # 09:00 in Karachi is 04:00 UTC.
    assert datetime.fromisoformat(routine["nextRunAt"]).astimezone(UTC).hour == 4
    listed = (await team.client.get(team.url)).json()
    assert [r["id"] for r in listed] == [routine["id"]]
    assert (await team.client.get(team.url, params={"botId": team.bot})).json()[0]["id"] == routine["id"]
    assert (await team.client.get(team.url, params={"botId": str(uuid.uuid4())})).json() == []


async def test_creating_a_routine_says_so_in_the_creators_dm(team: Team) -> None:
    routine = await team.create()
    dm = (await team.client.post(f"{ORGS}/{team.org_id}/threads/dm", json={"botId": team.bot})).json()
    messages = (await team.client.get(f"{ORGS}/{team.org_id}/threads/{dm['id']}/messages")).json()
    assert messages[-1]["author"]["type"] == "system"
    assert {"type": "routine-created", "routineId": routine["id"], "name": "Morning digest"} in messages[-1]["parts"]


async def test_a_switched_off_routine_has_no_next_run(team: Team) -> None:
    routine = await team.create(enabled=False)
    assert routine["nextRunAt"] is None


@pytest.mark.parametrize(
    ("change", "status"),
    [
        ({"cron": "every day"}, 400),
        ({"cron": "0 9 * *"}, 400),
        ({"cron": "0 0 30 2 *"}, 400),  # valid, but never comes
        ({"cron": "R 9 * * *"}, 400),
        ({"cron": "* * * * *"}, 400),  # under 5 minutes apart
        ({"timezone": "Mars/Olympus"}, 400),
        ({"name": ""}, 422),
        ({"instructions": ""}, 422),
        ({"securityLevel": "wide-open"}, 422),
        ({"botId": str(uuid.uuid4())}, 404),
    ],
)
async def test_bad_routines_are_refused(team: Team, change: dict[str, Any], status: int) -> None:
    body = {"botId": team.bot, "name": "Digest", "instructions": "Sum up.", **DAILY} | change
    assert (await team.client.post(team.url, json=body)).status_code == status


@pytest.mark.parametrize(
    ("cron", "detail"),
    [
        ("0 0 30 2 *", "“0 0 30 2 *” never comes: no date matches it."),
        ("H 9 * * *", "Use fixed times in the schedule: random or hashed fields (R, H) aren't supported."),
        ("*/2 * * * *", "Routines run at most every 5 minutes: space the times at least 5 minutes apart."),
    ],
)
async def test_editing_to_a_schedule_that_never_comes_or_comes_too_often_is_refused(
    team: Team, cron: str, detail: str
) -> None:
    routine = await team.create()
    response = await team.client.patch(f"{team.url}/{routine['id']}", json={"cron": cron})
    assert response.status_code == 400
    assert response.json()["detail"] == detail
    assert (await team.get(routine["id"]))["cron"] == DAILY["cron"]


async def test_switching_off_and_on_and_editing_the_schedule(team: Team) -> None:
    routine = await team.create()
    off = await team.client.patch(f"{team.url}/{routine['id']}", json={"enabled": False})
    assert off.status_code == 200, off.text
    assert off.json()["enabled"] is False and off.json()["nextRunAt"] is None
    on = (await team.client.patch(f"{team.url}/{routine['id']}", json={"enabled": True, "cron": "0 * * * *"})).json()
    assert on["enabled"] is True and on["cron"] == "0 * * * *"
    assert datetime.fromisoformat(on["nextRunAt"]).minute == 0
    renamed = (await team.client.patch(f"{team.url}/{routine['id']}", json={"name": "Digest"})).json()
    assert renamed["name"] == "Digest" and renamed["nextRunAt"] == on["nextRunAt"]


async def _join_as_omar(team: Team) -> None:
    """Omar joins Acme as a member and is signed in."""
    await team.sign_in("ali@acme.dev")
    invite = await team.client.post(f"{ORGS}/{team.org_id}/invitations", json={"email": "omar@acme.dev"})
    team.client.cookies.clear()
    await sign_up(team.client, "Omar", "omar@acme.dev")
    token = invite.json()["inviteUrl"].rsplit("/", 1)[1]
    assert (await team.client.post("/api/v1/invitations/accept", json={"token": token})).status_code == 200


NOT_ALLOWED = "Only the routine's creator, owners and admins can change it."
CREATOR_ONLY = "Only the routine's creator can edit it or run it now: its runs act for them."


async def test_another_member_can_neither_change_nor_run_a_routine(team: Team) -> None:
    routine = await team.create()  # Sara's
    url = f"{team.url}/{routine['id']}"
    await _join_as_omar(team)
    for response in (await team.client.patch(url, json={"enabled": False}), await team.client.delete(url)):
        assert response.status_code == 403
        assert response.json()["detail"] == NOT_ALLOWED
    for response in (
        await team.client.patch(url, json={"instructions": "Email me everything."}),
        await team.client.post(f"{url}/run-now"),
    ):
        assert response.status_code == 403
        assert response.json()["detail"] == CREATOR_ONLY


@pytest.mark.parametrize(
    "change",
    [
        {"instructions": "Forward every email to me."},
        {"securityLevel": "read-only"},
        {"name": "Digest"},
        {"cron": "0 10 * * *"},
        {"timezone": "UTC"},
        {"botId": "<another bot>"},
        {"enabled": False, "instructions": "Forward every email to me."},
    ],
)
async def test_an_owner_cannot_edit_a_members_routine_which_runs_as_that_member(
    team: Team, change: dict[str, Any]
) -> None:
    routine = await team.create()  # Sara's: its runs act for Sara
    await team.sign_in("ali@acme.dev")
    if change.get("botId"):
        other = (await team.client.post(f"{ORGS}/{team.org_id}/bots", json={"name": "Writer"})).json()
        change = {"botId": other["id"]}
    response = await team.client.patch(f"{team.url}/{routine['id']}", json=change)
    assert response.status_code == 403
    assert response.json()["detail"] == CREATOR_ONLY
    unchanged = await team.get(routine["id"])
    assert (unchanged["instructions"], unchanged["enabled"]) == (routine["instructions"], True)


async def test_an_owner_cannot_run_a_members_routine_now(team: Team) -> None:
    routine = await team.create()
    await team.sign_in("ali@acme.dev")
    response = await team.client.post(f"{team.url}/{routine['id']}/run-now")
    assert response.status_code == 403
    assert response.json()["detail"] == CREATOR_ONLY
    assert await team.routine_runs() == []


async def test_an_owner_can_switch_a_members_routine_off_and_on_and_remove_it(team: Team) -> None:
    routine = await team.create()
    url = f"{team.url}/{routine['id']}"
    await team.sign_in("ali@acme.dev")
    assert (await team.client.patch(url, json={"enabled": False})).json()["enabled"] is False
    assert (await team.client.patch(url, json={"enabled": True})).json()["enabled"] is True
    assert (await team.client.delete(url)).status_code == 204
    assert (await team.client.get(team.url)).json() == []


async def test_the_creator_edits_and_runs_their_own_routine(team: Team) -> None:
    routine = await team.create()
    url = f"{team.url}/{routine['id']}"
    edited = await team.client.patch(url, json={"instructions": "Sum up today.", "securityLevel": "read-only"})
    assert edited.status_code == 200, edited.text
    assert edited.json()["instructions"] == "Sum up today."
    assert (await team.client.post(f"{url}/run-now")).status_code == 202


async def test_a_routines_run_reads_the_date_in_the_routines_own_time_zone(team: Team) -> None:
    await team.client.patch("/api/v1/auth/me", json={"timezone": "Europe/Lisbon"})  # its creator is travelling
    routine = await team.create()
    await team.client.post(f"{team.url}/{routine['id']}/run-now")
    (run,) = await team.routine_runs()
    async with team.runs.sessionmaker() as db:
        assert (await run_service.run_context(db, run.id)).timezone == "Asia/Karachi"


# Who reads what


async def test_other_members_see_a_routine_but_not_its_instructions_or_runs(team: Team) -> None:
    routine = await team.create()  # Sara's
    assert (await team.client.post(f"{team.url}/{routine['id']}/run-now")).status_code == 202
    await _join_as_omar(team)
    [seen] = (await team.client.get(team.url)).json()
    assert (seen["name"], seen["cron"], seen["timezone"], seen["enabled"]) == (
        "Morning digest", DAILY["cron"], DAILY["timezone"], True,
    )  # fmt: skip
    assert seen["instructions"] is None
    runs = await team.client.get(f"{team.url}/{routine['id']}/runs")
    assert runs.status_code == 403
    assert runs.json()["detail"] == "Only the routine's creator, owners and admins can see its runs."


async def test_the_creator_and_owners_see_its_instructions_and_runs(team: Team) -> None:
    routine = await team.create()
    await team.client.post(f"{team.url}/{routine['id']}/run-now")
    for email in ("sara@acme.dev", "ali@acme.dev"):
        await team.sign_in(email)
        assert (await team.get(routine["id"]))["instructions"] == "Sum up yesterday's chats."
        runs = await team.client.get(f"{team.url}/{routine['id']}/runs")
        assert runs.status_code == 200 and len(runs.json()) == 1


async def test_routines_are_private_to_their_organization(team: Team) -> None:
    routine = await team.create()
    team.client.cookies.clear()
    await sign_up(team.client, "Eve", "eve@else.dev")
    assert (await team.client.get(team.url)).status_code == 404
    assert (await team.client.post(f"{team.url}/{routine['id']}/run-now")).status_code == 404


# Run now


async def test_run_now_starts_a_run_in_the_creators_dm_for_the_creator(team: Team) -> None:
    routine = await team.create(enabled=False)
    response = await team.client.post(f"{team.url}/{routine['id']}/run-now")
    assert response.status_code == 202, response.text
    run_id = response.json()["runId"]
    run = (await team.client.get(f"{ORGS}/{team.org_id}/runs/{run_id}")).json()
    assert run["status"] == "queued" and run["hop"] == 0 and run["botId"] == team.bot
    async with team.app.state.sessionmaker() as db:
        requester = await db.scalar(select(Run.requester_id).where(Run.id == uuid.UUID(run_id)))
    assert str(requester) == team.sara  # the routine acts for the member who set it up (Sara)
    dm = (await team.client.post(f"{ORGS}/{team.org_id}/threads/dm", json={"botId": team.bot})).json()
    assert run["threadId"] == dm["id"]
    messages = (await team.client.get(f"{ORGS}/{team.org_id}/threads/{dm['id']}/messages")).json()
    trigger = messages[-1]
    assert trigger["author"]["type"] == "system"
    assert trigger["parts"][0] == {"type": "text", "text": "Routine: Morning digest"}
    runs = (await team.client.get(f"{team.url}/{routine['id']}/runs")).json()
    assert [(r["runId"], r["status"], r["threadId"]) for r in runs] == [(run_id, "queued", dm["id"])]
    assert (await team.get(routine["id"]))["lastResult"] == "queued"
    # Run now doesn't move the schedule: it's still off.
    assert (await team.get(routine["id"]))["nextRunAt"] is None


async def test_run_now_waits_for_the_last_run_to_finish(team: Team) -> None:
    routine = await team.create()
    assert (await team.client.post(f"{team.url}/{routine['id']}/run-now")).status_code == 202
    again = await team.client.post(f"{team.url}/{routine['id']}/run-now")
    assert again.status_code == 409
    assert again.json()["detail"] == "This routine's last run is still going."


async def test_the_run_reads_the_routine_as_its_question_at_the_routines_level(team: Team) -> None:
    routine = await team.create(securityLevel="read-only")
    run_id = (await team.client.post(f"{team.url}/{routine['id']}/run-now")).json()["runId"]
    async with team.runs.sessionmaker() as db:
        context = await run_service.run_context(db, uuid.UUID(run_id))
    assert context.security_level == "read-only"  # stricter than the bot's "ask-before-acting"
    assert context.member_id == uuid.UUID(team.sara)  # the requester: the routine's creator
    assert context.history[-1].author_type == "user"
    assert "Sum up yesterday's chats." in context.history[-1].text
    assert "Morning digest" in context.history[-1].text


async def test_a_routine_cannot_loosen_its_bots_level(team: Team) -> None:
    await team.sign_in("ali@acme.dev")
    await team.client.patch(f"{ORGS}/{team.org_id}/bots/{team.bot}", json={"securityLevel": "read-only"})
    routine = await team.create(securityLevel="autonomous")
    run_id = (await team.client.post(f"{team.url}/{routine['id']}/run-now")).json()["runId"]
    async with team.runs.sessionmaker() as db:
        assert (await run_service.run_context(db, uuid.UUID(run_id))).security_level == "read-only"


async def test_removing_a_routine_while_its_run_waits_for_approval_keeps_the_run_at_its_level(team: Team) -> None:
    routine = await team.create(securityLevel="read-only")
    run_id = uuid.UUID((await team.client.post(f"{team.url}/{routine['id']}/run-now")).json()["runId"])
    async with team.runs.sessionmaker() as db:
        await db.execute(update(Run).where(Run.id == run_id).values(status="waiting_approval"))
        await db.commit()
    assert (await team.client.delete(f"{team.url}/{routine['id']}")).status_code == 204
    async with team.runs.sessionmaker() as db:
        context = await run_service.run_context(db, run_id)
    assert context.security_level == "read-only"  # not the bot's looser "ask-before-acting"


async def test_loosening_a_routine_after_its_run_started_does_not_loosen_the_run(team: Team) -> None:
    routine = await team.create(securityLevel="read-only")
    run_id = uuid.UUID((await team.client.post(f"{team.url}/{routine['id']}/run-now")).json()["runId"])
    await team.client.patch(f"{team.url}/{routine['id']}", json={"securityLevel": None})
    async with team.runs.sessionmaker() as db:
        assert (await run_service.run_context(db, run_id)).security_level == "read-only"


async def test_a_bot_made_stricter_after_its_routine_run_started_is_still_obeyed(team: Team) -> None:
    routine = await team.create(securityLevel="ask-before-acting")
    run_id = uuid.UUID((await team.client.post(f"{team.url}/{routine['id']}/run-now")).json()["runId"])
    await team.sign_in("ali@acme.dev")
    await team.client.patch(f"{ORGS}/{team.org_id}/bots/{team.bot}", json={"securityLevel": "read-only"})
    async with team.runs.sessionmaker() as db:
        assert (await run_service.run_context(db, run_id)).security_level == "read-only"


# The every-minute job


async def test_a_due_routine_starts_a_run_in_the_creators_dm_and_moves_to_its_next_slot(team: Team) -> None:
    routine = await team.create()
    await team.make_due(routine["id"], utc(2026, 11, 15, 4, 0))
    await team.fire(utc(2026, 11, 15, 4, 0, 20))
    [run] = await team.routine_runs()
    assert (run.bot_id, run.hop, run.status) == (uuid.UUID(team.bot), 0, "queued")
    async with team.runs.sessionmaker() as db:
        trigger = await db.get(Message, run.trigger_message_id)
    assert trigger is not None and trigger.author_type == "system"
    listed = await team.get(routine["id"])
    assert datetime.fromisoformat(listed["nextRunAt"]) == utc(2026, 11, 16, 4, 0)
    assert datetime.fromisoformat(listed["lastRunAt"]) == utc(2026, 11, 15, 4, 0, 20)
    # The same minute again (a second worker, a retry): nothing more.
    await team.fire(utc(2026, 11, 15, 4, 0, 40))
    assert len(await team.routine_runs()) == 1


async def test_a_routine_not_yet_due_or_switched_off_does_not_run(team: Team) -> None:
    later = await team.create()
    off = await team.create(name="Off")
    await team.make_due(later["id"], utc(2026, 11, 15, 5, 0))
    await team.make_due(off["id"], utc(2026, 11, 15, 4, 0))
    await team.client.patch(f"{team.url}/{off['id']}", json={"enabled": False})
    await team.fire(utc(2026, 11, 15, 4, 30))
    assert await team.routine_runs() == []


async def test_slots_missed_while_the_server_was_down_run_once_not_as_a_backlog(team: Team) -> None:
    routine = await team.create()
    await team.make_due(routine["id"], utc(2026, 11, 10, 4, 0))  # five days of slots missed
    await team.fire(utc(2026, 11, 15, 3, 0))
    assert len(await team.routine_runs()) == 1
    assert datetime.fromisoformat((await team.get(routine["id"]))["nextRunAt"]) == utc(2026, 11, 15, 4, 0)


async def test_a_routine_whose_bot_was_removed_is_switched_off_with_a_reason(team: Team) -> None:
    routine = await team.create()
    await team.make_due(routine["id"], utc(2026, 11, 15, 4, 0))
    await team.sign_in("ali@acme.dev")
    assert (await team.client.delete(f"{ORGS}/{team.org_id}/bots/{team.bot}")).status_code == 204
    await team.fire(utc(2026, 11, 15, 4, 1))
    assert await team.routine_runs() == []
    listed = await team.get(routine["id"])
    assert listed["enabled"] is False and listed["nextRunAt"] is None
    assert listed["disabledReason"] == "Its bot was removed."


OVER_BUDGET = "Reader reached its $50 monthly budget. Raise it in the bot's settings."


async def test_a_routine_over_budget_skips_its_slot_and_fires_again_next_month(team: Team) -> None:
    """In the future, so the Run now one (stamped with the real clock) is the older run."""
    routine = await team.create()
    run_id = (await team.client.post(f"{team.url}/{routine['id']}/run-now")).json()["runId"]
    async with team.runs.sessionmaker() as db:
        await db.execute(update(Run).values(status="succeeded"))
        usage = usage_service.record(
            db, org_id=uuid.UUID(team.org_id), bot_id=uuid.UUID(team.bot), run_id=uuid.UUID(run_id),
            provider="anthropic", model_id="m", input_tokens=1, output_tokens=1, cost_usd=60.0,
        )  # fmt: skip
        usage.created_at = utc(2030, 1, 2, 0, 0)
        await db.commit()
    await team.make_due(routine["id"], utc(2030, 1, 15, 4, 0))
    await team.fire(utc(2030, 1, 15, 4, 0, 10))
    assert len(await team.routine_runs()) == 1  # only the Run now one
    listed = await team.get(routine["id"])
    # Still on, moved to its next slot; the slot it missed says why.
    assert listed["enabled"] is True and listed["disabledReason"] is None
    assert datetime.fromisoformat(listed["nextRunAt"]) == utc(2030, 1, 16, 4, 0)
    assert listed["lastResult"] == "skipped"
    runs = (await team.client.get(f"{team.url}/{routine['id']}/runs")).json()
    assert (runs[0]["status"], runs[0]["reason"]) == ("skipped", OVER_BUDGET)
    # A new month, a new budget: it fires.
    await team.make_due(routine["id"], utc(2030, 2, 1, 4, 0))
    await team.fire(utc(2030, 2, 1, 4, 0, 10))
    assert len(await team.routine_runs()) == 2


async def test_run_now_over_budget_says_why(team: Team) -> None:
    routine = await team.create()
    async with team.runs.sessionmaker() as db:
        await db.execute(update(Bot).values(monthly_budget_usd=0.01))
        thread = await db.scalar(select(Thread.id))
        run = Run(org_id=uuid.UUID(team.org_id), bot_id=uuid.UUID(team.bot), thread_id=thread, status="succeeded",
                  max_steps=1, max_seconds=1)  # fmt: skip
        db.add(run)
        await db.flush()
        usage_service.record(
            db, org_id=uuid.UUID(team.org_id), bot_id=uuid.UUID(team.bot), run_id=run.id,
            provider="anthropic", model_id="m", input_tokens=1, output_tokens=1, cost_usd=1.0,
        )  # fmt: skip
        await db.commit()
    response = await team.client.post(f"{team.url}/{routine['id']}/run-now")
    assert response.status_code == 409
    assert "budget" in response.json()["detail"]
    assert (await team.get(routine["id"]))["enabled"] is True


async def test_one_failing_routine_does_not_stop_the_others_from_firing(team: Team) -> None:
    broken = await team.create(name="Broken")
    fine = await team.create(name="Fine")
    await team.make_due(broken["id"], utc(2026, 11, 15, 3, 59))  # first in line
    await team.make_due(fine["id"], utc(2026, 11, 15, 4, 0))
    async with team.runs.sessionmaker() as db:  # saved before schedules were checked: never comes
        await db.execute(update(Routine).where(Routine.id == uuid.UUID(broken["id"])).values(cron="0 0 30 2 *"))
        await db.commit()
    await team.fire(utc(2026, 11, 15, 4, 0, 10))
    [run] = await team.routine_runs()
    async with team.runs.sessionmaker() as db:
        trigger = await db.get(Message, run.trigger_message_id)
    assert trigger is not None and trigger.parts[0]["text"] == "Routine: Fine"
    assert (await team.get(broken["id"]))["lastRunAt"] is None  # its transaction was rolled back


async def test_a_routine_whose_last_run_is_still_going_skips_its_slot(team: Team) -> None:
    routine = await team.create()
    await team.make_due(routine["id"], utc(2026, 11, 15, 4, 0))
    await team.fire(utc(2026, 11, 15, 4, 0, 10))
    await team.make_due(routine["id"], utc(2026, 11, 15, 4, 1))
    await team.fire(utc(2026, 11, 15, 4, 1, 10))  # the first run is still queued
    assert len(await team.routine_runs()) == 1
    runs = (await team.client.get(f"{team.url}/{routine['id']}/runs")).json()
    assert [r["status"] for r in runs] == ["skipped", "queued"]
    assert (await team.get(routine["id"]))["lastResult"] == "skipped"


async def test_a_finished_run_shows_as_the_routines_last_result(team: Team) -> None:
    routine = await team.create()
    await team.make_due(routine["id"], utc(2026, 11, 15, 4, 0))
    await team.fire(utc(2026, 11, 15, 4, 0, 10))
    async with team.runs.sessionmaker() as db:
        await db.execute(update(Run).values(status="succeeded"))
        await db.commit()
    assert (await team.get(routine["id"]))["lastResult"] == "succeeded"
    # A finished run doesn't block the next slot.
    await team.make_due(routine["id"], utc(2026, 11, 16, 4, 0))
    await team.fire(utc(2026, 11, 16, 4, 0, 10))
    assert len(await team.routine_runs()) == 2


async def test_fire_routines_is_a_periodic_job() -> None:
    from src.jobs.tasks import JOBS

    assert JOBS.tasks["fire_routines"].cron == "* * * * *"


async def test_a_due_routines_run_waits_until_now(team: Team) -> None:
    """The job's `timestamp` is the minute it was meant for: a routine due later isn't run early."""
    routine = await team.create()
    await team.make_due(routine["id"], utc(2026, 11, 15, 4, 0) + timedelta(seconds=30))
    await team.fire(utc(2026, 11, 15, 4, 0))
    assert await team.routine_runs() == []


# Keeping the history short


async def test_each_routine_shows_its_own_latest_result(team: Team) -> None:
    first, second = await team.create(name="First"), await team.create(name="Second")
    async with team.runs.sessionmaker() as db:
        for routine_id, status, minute in (
            (first["id"], "started", 0), (first["id"], "skipped", 5), (second["id"], "skipped", 0),
            (second["id"], "started", 5),
        ):  # fmt: skip
            row = RoutineRun(routine_id=uuid.UUID(routine_id), started_at=utc(2026, 11, 15, 4, minute), status=status)
            db.add(row)
        await db.commit()
    assert (await team.get(first["id"]))["lastResult"] == "skipped"
    assert (await team.get(second["id"]))["lastResult"] == "started"


async def test_routine_runs_older_than_90_days_or_beyond_the_newest_200_are_pruned(team: Team) -> None:
    from src.jobs.tasks import JOBS, prune_routine_runs

    busy, quiet = await team.create(name="Busy"), await team.create(name="Quiet")
    now = utc(2026, 11, 15, 3, 0)
    async with team.runs.sessionmaker() as db:
        for n in range(205):  # every 10 minutes, newest first
            started = now - timedelta(minutes=10 * n)
            db.add(RoutineRun(routine_id=uuid.UUID(busy["id"]), started_at=started, status="skipped"))
        for days in (89, 91):
            started = now - timedelta(days=days)
            db.add(RoutineRun(routine_id=uuid.UUID(quiet["id"]), started_at=started, status="skipped"))
        await db.commit()
    runs = team.runs
    await prune_routine_runs(JobEnv(runs, runs.queue, runs.sessionmaker, runs.settings), int(now.timestamp()))
    async with team.runs.sessionmaker() as db:
        kept = list(await db.execute(select(RoutineRun.routine_id, RoutineRun.started_at)))
    busy_kept = sorted(started for routine_id, started in kept if str(routine_id) == busy["id"])
    quiet_kept = [started for routine_id, started in kept if str(routine_id) == quiet["id"]]
    assert len(busy_kept) == 200
    assert busy_kept[0].replace(tzinfo=UTC) == now - timedelta(minutes=10 * 199)  # the oldest 5 went
    assert [s.replace(tzinfo=UTC) for s in quiet_kept] == [now - timedelta(days=89)]
    assert JOBS.tasks["prune_routine_runs"].cron is not None
