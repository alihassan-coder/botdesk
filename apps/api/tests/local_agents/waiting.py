"""Shared steps for the tests of waiting (ADR 0040): an app that can go on with a turn it had, the minute's
cron at any moment, and what people see of a turn that waits."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import update

from src.jobs.queue import JobEnv
from src.jobs.tasks import expire_local_turns
from src.models import LocalTurn
from tests.local_agents.conftest import Desk

EMAIL = {"to": "ali@example.com", "subject": "Launch", "body": "We launch on Friday."}
SEND = {"callId": "c1", "name": "demo__send_email", "arguments": EMAIL}
RUN_TESTS = {
    "requestId": "r1",
    "tool": "Bash",
    "kind": "execute",
    "title": "Run a command",
    "input": {"command": "pytest"},
}
EDIT = {"type": "step", "id": "s1", "title": "Edited app.py", "kind": "edit", "tool": "Edit", "status": "succeeded"}
READ = {"type": "step", "id": "s2", "title": "Read app.py", "kind": "read", "tool": "Read", "status": "succeeded"}
SESSION = {"type": "session", "id": "session-1"}
MINUTE = timedelta(minutes=1)
HOUR = timedelta(hours=1)


async def cron(desk: Desk, *, later: timedelta = timedelta()) -> None:
    runs = desk.app.state.runs
    now = datetime.now(UTC) + later
    await expire_local_turns(JobEnv(runs, runs.queue, runs.sessionmaker, runs.settings), int(now.timestamp()))
    await desk.idle()


async def working(desk: Desk, *events: dict[str, Any]) -> tuple[str, dict[str, Any], uuid.UUID]:
    """Ali's app works on a turn of a fresh request: (the chat, the turn, the run)."""
    thread = await desk.dm()
    run_id = await desk.send(thread, "Fix the failing test")
    turn = await desk.take_turn(running=[])
    if events:
        assert (await desk.send_events(turn["id"], *events)).status_code == 200
    return thread, turn, run_id


async def out_of_plan(desk: Desk, turn_id: str, resets_at: datetime | None = None, **body: Any) -> None:
    limit = {"resetsAt": resets_at.isoformat() if resets_at else None, "name": "session"}
    told = await desk.finish(turn_id, status="failed", error="You've hit your limit.", limit=limit, **body)
    assert told.status_code == 204, told.text


async def app_closed(desk: Desk, run_id: uuid.UUID, *, ago: timedelta = MINUTE) -> None:
    """The app went away (closed, crashed, no power): the last anyone heard of its turn is this long ago, a
    minute after it took it."""
    async with desk.db() as db:
        heard = datetime.now(UTC) - ago
        times = {"taken_at": heard - MINUTE, "started_at": heard - MINUTE, "last_event_at": heard}
        await db.execute(update(LocalTurn).where(LocalTurn.run_id == run_id).values(**times))
        await db.commit()


async def view(desk: Desk, thread: str) -> dict[str, Any]:
    """The turn as a chat opened now shows it."""
    runs = (await desk.client.get(f"{thread}/runs", params={"active": True})).json()["runs"]
    [turn] = [run["localTurn"] for run in runs if run["localTurn"]]
    shown: dict[str, Any] = turn
    return shown


async def answer(desk: Desk, *, approve: bool = True) -> None:
    """Ali answers the only question there is."""
    [approval] = (await desk.client.get(f"{desk.org}/approvals", params={"status": "pending"})).json()
    decision = {"decision": "approve" if approve else "deny"}
    decided = await desk.client.post(f"{desk.org}/approvals/{approval['id']}/decide", json=decision)
    assert decided.status_code == 200, decided.text
    await desk.idle()
