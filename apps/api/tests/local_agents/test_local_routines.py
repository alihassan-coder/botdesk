"""A routine of a bot that works through Claude Code (ADR 0054): it does one thing at a time in a chat, so a question
nobody answered does hold up its next run, but not for ever."""

from datetime import timedelta

from sqlalchemy import select, update

from src.core.database import utcnow
from src.jobs.queue import JobEnv
from src.jobs.tasks import fire_routines
from src.models import Approval, Routine, Run
from src.models.routine import RoutineRun
from src.services import routine_service
from tests.local_agents.conftest import Desk
from tests.local_agents.test_local_tools import EMAIL
from tests.local_agents.waiting import HOUR, cron
from tests.support.jobs import jobs_held


async def _slot(desk: Desk, *, later: timedelta) -> None:
    runs = desk.app.state.runs
    now = utcnow() + later
    async with desk.db() as db:
        await db.execute(update(Routine).values(next_run_at=now))
        await db.commit()
    env = JobEnv(runs=runs, queue=runs.queue, sessionmaker=runs.sessionmaker, settings=runs.settings)
    async with jobs_held(runs):
        await fire_routines(env, timestamp=int(now.timestamp()) + 1)
    await desk.idle()


async def test_its_old_question_gives_way_to_the_next_morning(desk: Desk) -> None:
    body = {"botId": desk.bot_id, "name": "Digest", "instructions": "Email the digest.", "cron": "0 9 * * *"}
    assert (await desk.client.post(f"{desk.org}/routines", json=body | {"timezone": "UTC"})).status_code == 201
    await _slot(desk, later=timedelta())
    turn = await desk.take_turn(running=[])
    asked = await desk.post(
        turn["id"], "tool-calls", {"callId": "c1", "name": "demo__send_email", "arguments": EMAIL}, wait=0
    )
    assert asked.status_code == 200, asked.text

    await _slot(desk, later=6 * HOUR)  # it may still be answered today
    async with desk.db() as db:
        assert await db.scalar(select(RoutineRun.reason).where(RoutineRun.status == "skipped")) == (
            routine_service.WAITS_FOR_AN_ANSWER
        )

    await _slot(desk, later=24 * HOUR)
    async with desk.db() as db:
        approval = await db.scalar(select(Approval))
        assert approval is not None
        assert (approval.status, approval.note) == ("expired", routine_service.RAN_AGAIN)
        assert [run.status for run in await db.scalars(select(Run).order_by(Run.created_at))] == [
            "waiting_desktop",
            "queued",
        ]
    await desk.finish(turn["id"], reply="Nobody said yes, so I didn't send it.")
    await cron(desk, later=HOUR)  # well within the day a turn waits for its computer
    async with desk.db() as db:
        assert [run.status for run in await db.scalars(select(Run).order_by(Run.created_at))] == [
            "succeeded",
            "waiting_desktop",
        ]


async def test_run_now_asks_for_the_answer_instead_of_queueing_behind_an_old_question(desk: Desk) -> None:
    body = {"botId": desk.bot_id, "name": "Digest", "instructions": "Email the digest.", "cron": "0 9 * * *"}
    routine = (await desk.client.post(f"{desk.org}/routines", json=body | {"timezone": "UTC"})).json()
    await _slot(desk, later=timedelta())
    turn = await desk.take_turn(running=[])
    await desk.post(turn["id"], "tool-calls", {"callId": "c1", "name": "demo__send_email", "arguments": EMAIL}, wait=0)
    async with desk.db() as db:  # asked yesterday
        await db.execute(update(Approval).values(created_at=utcnow() - 13 * HOUR))
        await db.commit()

    pressed = await desk.client.post(f"{desk.org}/routines/{routine['id']}/run-now")

    assert pressed.status_code == 409, pressed.text
    assert pressed.json()["detail"] == routine_service.WAITS_FOR_AN_ANSWER
    async with desk.db() as db:
        assert len(list(await db.scalars(select(Run)))) == 1
