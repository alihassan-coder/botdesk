"""How long a local turn may wait (ADR 0033): a turn nobody's desktop takes in time expires, and a desktop
that stops calling in about the turn it works on has lost it. Either way the run carries on with the backup
model, or fails saying why. A run whose turn ended while nobody resumed it is picked up again."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from src.jobs.queue import JobEnv
from src.jobs.tasks import expire_local_turns
from src.models import LocalTurn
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
