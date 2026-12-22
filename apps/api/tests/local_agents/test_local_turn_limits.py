"""How long a local turn may wait (ADR 0033): a turn nobody's desktop takes in time expires, and a desktop
that stops calling in about the turn it works on has lost it. Either way the run carries on with the backup
model, or fails saying why. A run whose turn ended while nobody resumed it is picked up again."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.jobs.queue import JobEnv
from src.jobs.tasks import expire_local_turns
from src.models import Approval, LocalTurn, Task
from src.services import run_service
from tests.local_agents.conftest import BACKUP, Desk


async def _cron(desk: Desk, *, later: timedelta) -> None:
    runs = desk.app.state.runs
    now = datetime.now(UTC) + later
    await expire_local_turns(JobEnv(runs, runs.queue, runs.sessionmaker, runs.settings), int(now.timestamp()))
    await desk.idle()


async def test_a_turn_nobody_takes_in_five_minutes_expires_and_the_run_fails_saying_why(desk: Desk) -> None:
    thread = await desk.dm()
    run_id = await desk.send(thread, "Fix the failing test")

    await _cron(desk, later=timedelta(minutes=4))
    assert (await desk.run(run_id)).status == "waiting_desktop"  # not yet

    await _cron(desk, later=timedelta(minutes=5, seconds=1))
    assert (await desk.turn(run_id)).state == "expired"
    failed = await desk.run(run_id)
    assert (failed.status, failed.error_code) == ("failed", "local_agent_unavailable")
    assert failed.error == "Ali's PC didn't pick this up in 5 minutes. Is the BotDesk app open?"
    assert (await desk.take()).status_code == 204  # too late to take it


async def test_with_a_backup_an_expired_turn_is_answered_by_the_backup(desk: Desk) -> None:
    await desk.bot(backup_model_id=BACKUP)
    thread = await desk.dm()
    run_id = await desk.send(thread, "Fix the failing test")

    await _cron(desk, later=timedelta(minutes=6))

    assert (await desk.run(run_id)).status == "succeeded"
    reply = (await desk.messages(thread))[-1]
    assert reply["parts"][-1]["text"] == "Done."
    assert reply["id"] == str((await desk.turn(run_id)).reply_message_id)


async def test_a_desktop_that_goes_quiet_loses_its_turn(desk: Desk) -> None:
    thread = await desk.dm()
    run_id = await desk.send(thread, "Fix the failing test")
    turn = await desk.take_turn()
    await desk.send_events(turn["id"])  # a heartbeat now

    await _cron(desk, later=timedelta(seconds=100))
    assert (await desk.turn(run_id)).state == "working"

    await _cron(desk, later=timedelta(seconds=121))
    failed = await desk.run(run_id)
    assert (failed.status, failed.error) == ("failed", "Lost contact with Ali's PC.")
    assert (await desk.send_events(turn["id"])).status_code == 409

    await desk.bot(backup_model_id=BACKUP)
    again = await desk.send(thread, "Try again")
    await desk.take_turn()
    await _cron(desk, later=timedelta(seconds=121))
    assert (await desk.run(again)).status == "succeeded"


async def test_a_run_whose_turn_ended_unseen_is_picked_up_again(desk: Desk) -> None:
    thread = await desk.dm()
    run_id = await desk.send(thread, "Fix the failing test")
    async with desk.db() as db:
        assert (run_id, (await desk.run(run_id)).thread_id) not in await run_service.runs_to_pick_up(db)
        # The turn ends, but the job that would resume the run is lost (a crash between the two).
        await db.execute(
            update(LocalTurn).where(LocalTurn.run_id == run_id).values(state="succeeded", reply="Fixed it.")
        )
        await db.commit()
        assert (run_id, (await desk.run(run_id)).thread_id) in await run_service.runs_to_pick_up(db)

    await desk.app.state.runs.take_turn(run_id)

    assert (await desk.run(run_id)).status == "succeeded"
    assert (await desk.messages(thread))[-1]["parts"][-1]["text"] == "Fixed it."


async def test_a_turn_unknown_to_the_run_is_never_picked_up_while_open(desk: Desk) -> None:
    thread = await desk.dm()
    run_id = await desk.send(thread, "Fix the failing test")
    await desk.take_turn()

    assert await desk.app.state.runs.take_turn(run_id) is True  # its turn is working: nothing to do
    assert (await desk.run(run_id)).status == "waiting_desktop"
    assert uuid.UUID(str(run_id))


async def test_a_turn_that_ends_before_its_run_has_paused_still_resumes_it(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A fast desktop can finish the turn between the run making it and the run pausing for it."""
    real_pause = run_service.pause_run

    async def finished_first(db: AsyncSession, run_id: uuid.UUID, *, status: str, error: str | None = None) -> bool:
        if status == "waiting_desktop":  # the desktop's finish lands just before the pause
            done = {"state": "succeeded", "reply": "Done already.", "finished_at": datetime.now(UTC)}
            await db.execute(update(LocalTurn).where(LocalTurn.run_id == run_id).values(**done))
        return await real_pause(db, run_id, status=status, error=error)

    monkeypatch.setattr(run_service, "pause_run", finished_first)
    thread = await desk.dm()

    run_id = await desk.send(thread, "Fix the failing test")
    await desk.idle()

    assert (await desk.run(run_id)).status == "succeeded"
    assert (await desk.messages(thread))[-1]["parts"][-1]["text"] == "Done already."


# The clock counts working time only (ADR 0040)


async def _working_since(desk: Desk, run_id: uuid.UUID, ago: timedelta) -> None:
    """Its desktop took the turn that long ago and still calls in."""
    now = datetime.now(UTC)
    async with desk.db() as db:
        taken = {"started_at": now - ago, "created_at": now - ago, "last_event_at": now}
        await db.execute(update(LocalTurn).where(LocalTurn.run_id == run_id).values(**taken))
        await db.commit()


async def _ask(desk: Desk, turn_id: str, request_id: str = "r1") -> str:
    question = {"requestId": request_id, "tool": "Bash", "kind": "execute", "title": "Run a command", "input": {}}
    asked = (await desk.post(turn_id, "permissions", question)).json()
    assert asked["decision"] == "pending"
    return str(asked["approvalId"])


async def test_a_turn_that_works_for_over_an_hour_is_ended(desk: Desk) -> None:
    run_id = await desk.send(await desk.dm(), "Fix the failing test")
    await desk.take_turn()

    await _working_since(desk, run_id, timedelta(minutes=61))
    await _cron(desk, later=timedelta())
    assert (await desk.turn(run_id)).state == "working"  # the app stops it at 60 minutes, and says so

    await _working_since(desk, run_id, timedelta(minutes=63))
    await _cron(desk, later=timedelta())
    failed = await desk.run(run_id)
    assert (failed.status, failed.error) == ("failed", "Claude Code on Ali's PC ran past its 60 minutes limit.")


async def test_waiting_for_a_persons_answer_doesnt_use_up_the_turns_time(desk: Desk) -> None:
    """Ali answers after lunch: the work is still there, and his yes counts."""
    run_id = await desk.send(await desk.dm(), "Fix the failing test")
    turn = await desk.take_turn()
    approval_id = await _ask(desk, turn["id"])
    now = datetime.now(UTC)
    await _working_since(desk, run_id, timedelta(hours=3))
    async with desk.db() as db:
        await db.execute(update(Approval).values(created_at=now - timedelta(hours=2, minutes=50)))
        await db.commit()

    await _cron(desk, later=timedelta())
    assert (await desk.turn(run_id)).state == "working"

    decided = await desk.client.post(f"{desk.org}/approvals/{approval_id}/decide", json={"decision": "approve"})
    assert decided.status_code == 200, decided.text
    await _cron(desk, later=timedelta())  # ten minutes of work and two hours fifty of waiting
    assert (await desk.turn(run_id)).state == "working"

    async with desk.db() as db:  # had he answered an hour ago, the agent would have worked for longer than it may
        await db.execute(update(Approval).values(decided_at=now - timedelta(hours=1)))
        await db.commit()
    await _cron(desk, later=timedelta())
    assert (await desk.turn(run_id)).state == "failed"


async def test_a_question_of_a_local_agent_stays_open_as_long_as_any_bots(desk: Desk) -> None:
    await desk.send(await desk.dm(), "Fix the failing test")
    await _ask(desk, (await desk.take_turn())["id"])

    async with desk.db() as db:
        [approval] = await db.scalars(select(Approval))
    lasts = approval.expires_at - approval.created_at
    hours = desk.app.state.runs.settings.approval_expiry_hours
    assert abs(lasts - timedelta(hours=hours)) < timedelta(minutes=1)


async def test_waits_that_overlap_count_once_and_a_teammates_work_stops_the_clock(desk: Desk) -> None:
    body = {"name": "Sales", "role": "Outreach", "securityLevel": "autonomous"}
    assert (await desk.client.post(f"{desk.org}/bots", json=body)).status_code == 201
    run_id = await desk.send(await desk.dm(), "Prepare the launch")
    turn = await desk.take_turn()
    await _ask(desk, turn["id"], "r1")
    await _ask(desk, turn["id"], "r2")
    handoff = {"callId": "c1", "name": "team__handoff", "arguments": {"bot": "@sales", "task": "Draft the email"}}
    assert (await desk.post(turn["id"], "tool-calls", handoff)).status_code == 200
    await desk.idle()
    now = datetime.now(UTC)

    async def waits(question_until: timedelta, task_until: timedelta) -> None:
        """Both questions from two hours ago, the task from an hour and a half ago."""
        async with desk.db() as db:
            asked = {"created_at": now - timedelta(hours=2), "decided_at": now - question_until, "status": "denied"}
            await db.execute(update(Approval).values(**asked))
            handed = {"created_at": now - timedelta(minutes=90), "finished_at": now - task_until}
            await db.execute(update(Task).values(**handed))
            await db.commit()

    await _working_since(desk, run_id, timedelta(hours=2, minutes=30))
    await waits(timedelta(minutes=60), timedelta(minutes=30))  # worked: 30 minutes before, 30 after
    await _cron(desk, later=timedelta())
    assert (await desk.turn(run_id)).state == "working"

    await waits(timedelta(minutes=100), timedelta(minutes=50))  # 30 before, 10 between, 50 after
    await _cron(desk, later=timedelta())
    assert (await desk.turn(run_id)).state == "failed"
