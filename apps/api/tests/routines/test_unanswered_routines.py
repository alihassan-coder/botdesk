"""A routine whose question nobody answers still runs the next morning (ADR 0054): the old questions wait beside the
new one, only a few of them, and the bot goes on answering in the same chat."""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, update

from src.jobs.queue import JobEnv
from src.jobs.tasks import fire_routines
from src.models import Approval, Routine, Run
from src.models.routine import RoutineRun
from src.services import approval_service, routine_service
from tests.conftest import TEST_SETTINGS, FakeProviders, api_client, sign_up
from tests.follow_ups.world import World
from tests.support.jobs import jobs_held

EMAIL: tuple[str, dict[str, Any]] = (
    "demo__send_email",
    {"to": "team@acme.dev", "subject": "Digest", "body": "All quiet."},
)
MONDAY = datetime(2027, 3, 1, 4, 0, tzinfo=UTC)  # 9:00 in Karachi


@pytest.fixture
async def world(providers: FakeProviders) -> AsyncIterator[World]:
    """Ali's bot Sam asks before it sends, and emails a digest every morning at 9:00."""
    async with api_client(TEST_SETTINGS, providers) as (app, client):
        me = await sign_up(client)
        org = f"/api/v1/orgs/{me['organizations'][0]['id']}"
        bot = (await client.post(f"{org}/bots", json={"name": "Sam"})).json()
        body = {"botId": bot["id"], "name": "Digest", "instructions": "Email the digest.", "cron": "0 9 * * *"}
        made = await client.post(f"{org}/routines", json=body | {"timezone": "Asia/Karachi"})
        assert made.status_code == 201, made.text
        thread = (await client.post(f"{org}/threads/dm", json={"botId": bot["id"]})).json()
        app.state.runs.enabled = True
        world = World(app, client, org, bot["id"], f"{org}/threads/{thread['id']}", now=MONDAY)
        world.plan(EMAIL)
        async with world.runs.sessionmaker() as db:
            await db.execute(update(Routine).values(next_run_at=MONDAY))
            await db.commit()
        yield world


async def _mornings(world: World, count: int) -> None:
    runs = world.runs
    env = JobEnv(runs=runs, queue=runs.queue, sessionmaker=runs.sessionmaker, settings=runs.settings)
    for _ in range(count):
        async with jobs_held(runs):  # the run it starts would share the one connection with what it still closes
            await fire_routines(env, timestamp=int(world.now.timestamp()))
        await runs.wait_until_idle()
        world.now += timedelta(days=1)


async def _approvals(world: World) -> list[Approval]:
    async with world.runs.sessionmaker() as db:
        return list(await db.scalars(select(Approval).order_by(Approval.created_at)))


async def _skipped(world: World) -> list[str | None]:
    async with world.runs.sessionmaker() as db:
        return list(await db.scalars(select(RoutineRun.reason).where(RoutineRun.status == "skipped")))


async def test_three_mornings_with_nobody_answering_are_three_runs(world: World) -> None:
    await _mornings(world, 3)

    assert [run.status for run in await world.all_runs()] == ["waiting_approval"] * 3
    assert [approval.status for approval in await _approvals(world)] == ["pending"] * 3
    assert await _skipped(world) == []


async def test_on_the_fourth_the_oldest_question_gives_way_and_says_why(world: World) -> None:
    await _mornings(world, 4)

    first, *others = await _approvals(world)
    assert (first.status, first.note) == ("expired", routine_service.RAN_AGAIN)
    assert [approval.status for approval in others] == ["pending"] * 3
    oldest, *later = await world.all_runs()
    assert oldest.status == "succeeded"  # told no, it ends instead of waiting for ever
    assert [run.status for run in later] == ["waiting_approval"] * 3


async def test_a_question_that_cant_be_closed_doesnt_hold_up_the_routine(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _mornings(world, 3)

    async def broken(*_: Any, **__: Any) -> bool:
        raise RuntimeError("the lock of a chat that sorts before this one")

    with monkeypatch.context() as patch:
        patch.setattr(approval_service, "expire", broken)
        await _mornings(world, 1)
    assert len(await world.all_runs()) == 4
    assert [approval.status for approval in await _approvals(world)] == ["pending"] * 4

    await _mornings(world, 1)  # the next morning closes both
    assert [approval.status for approval in await _approvals(world)] == ["expired"] * 2 + ["pending"] * 3


async def test_an_older_question_can_still_be_answered(world: World) -> None:
    await _mornings(world, 2)
    monday, _ = await _approvals(world)
    decided = await world.client.post(f"{world.org}/approvals/{monday.id}/decide", json={"decision": "approve"})
    assert decided.status_code == 200, decided.text
    await world.runs.wait_until_idle()
    assert [run.status for run in await world.all_runs()] == ["succeeded", "waiting_approval"]


async def test_the_bot_still_answers_in_that_chat(world: World) -> None:
    await _mornings(world, 2)
    world.plan()
    assert (await world.ask("Are you there?")).status == "succeeded"


async def test_a_run_somebody_must_check_holds_the_routine_and_says_so(world: World) -> None:
    await _mornings(world, 1)
    async with world.runs.sessionmaker() as db:
        await db.execute(update(Run).values(status="needs_attention"))
        await db.commit()
    await _mornings(world, 1)
    assert len(await world.all_runs()) == 1
    assert await _skipped(world) == [routine_service.NEEDS_A_CHECK]


async def test_one_still_at_work_holds_the_routine(world: World) -> None:
    await _mornings(world, 1)
    async with world.runs.sessionmaker() as db:
        await db.execute(update(Run).values(status="running"))
        await db.commit()
    await _mornings(world, 1)
    assert await _skipped(world) == [routine_service.STILL_GOING]
    routine_id = (await world.client.get(f"{world.org}/routines")).json()[0]["id"]
    refused = await world.client.post(f"{world.org}/routines/{uuid.UUID(routine_id)}/run-now")
    assert (refused.status_code, refused.json()["detail"]) == (409, routine_service.STILL_GOING)
