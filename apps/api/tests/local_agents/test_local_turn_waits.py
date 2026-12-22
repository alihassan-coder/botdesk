"""A local turn waits and carries on instead of failing (ADR 0040): for a plan's limit to reset, for a computer
that is away, and for one that went quiet in the middle. It goes on by continuing the agent's own session, and
nothing the agent already did is ever done again blindly."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, update

from src.core.database import as_utc
from src.jobs.queue import JobEnv
from src.jobs.tasks import expire_local_turns
from src.models import LocalTurn, RunEvent, ToolExecution
from src.services import local_turn_service
from tests.local_agents.conftest import BACKUP, Desk
from tests.local_agents.desktops import DESKTOP, agent, bearer, report

EMAIL = {"to": "ali@example.com", "subject": "Launch", "body": "We launch on Friday."}
EDIT = {"type": "step", "id": "s1", "title": "Edited app.py", "kind": "edit", "tool": "Edit", "status": "succeeded"}
READ = {"type": "step", "id": "s1", "title": "Read app.py", "kind": "read", "tool": "Read", "status": "succeeded"}
SESSION = {"type": "session", "id": "session-1"}
HOUR = timedelta(hours=1)


async def cron(desk: Desk, *, later: timedelta = timedelta()) -> None:
    runs = desk.app.state.runs
    now = datetime.now(UTC) + later
    await expire_local_turns(JobEnv(runs, runs.queue, runs.sessionmaker, runs.settings), int(now.timestamp()))
    await desk.idle()


async def working(desk: Desk, *events: dict[str, Any]) -> tuple[str, dict[str, Any], uuid.UUID]:
    thread = await desk.dm()
    run_id = await desk.send(thread, "Fix the failing test")
    turn = await desk.take_turn()
    if events:
        assert (await desk.send_events(turn["id"], *events)).status_code == 200
    return thread, turn, run_id


async def out_of_plan(desk: Desk, turn_id: str, resets_at: datetime | None, **body: Any) -> None:
    limit = {"resetsAt": resets_at.isoformat() if resets_at else None, "name": "session"}
    told = await desk.finish(turn_id, status="failed", error="You've hit your limit.", limit=limit, **body)
    assert told.status_code == 204, told.text


async def view(desk: Desk, thread: str) -> dict[str, Any]:
    """The turn as a chat opened now shows it."""
    [run] = (await desk.client.get(f"{thread}/runs", params={"active": True})).json()["runs"]
    turn: dict[str, Any] = run["localTurn"]
    return turn


async def past_the_grace(desk: Desk, run_id: uuid.UUID) -> None:
    """The app asked for work, and half a minute later nothing has said that the agent still runs."""
    assert (await desk.take()).status_code == 204
    async with desk.db() as db:
        long_ago = datetime.now(UTC) - timedelta(seconds=1)
        await db.execute(update(LocalTurn).where(LocalTurn.run_id == run_id).values(resume_at=long_ago))
        await db.commit()


# The plan's limit


async def test_a_turn_waits_for_the_plans_reset_then_continues_its_session(desk: Desk) -> None:
    thread, turn, run_id = await working(desk, SESSION, {"type": "text", "text": "Looking at it."}, EDIT)
    resets = datetime.now(UTC) + 2 * HOUR

    await out_of_plan(desk, turn["id"], resets)

    assert (await desk.run(run_id)).status == "waiting_desktop"
    shown = await view(desk, thread)
    assert (shown["state"], shown["waitingReason"]) == ("waiting_limit", "limit")
    assert datetime.fromisoformat(shown["resumeAt"]) - resets == timedelta(minutes=1)
    assert shown["waitingSince"] and shown["requesterId"]
    assert (await desk.take()).status_code == 204
    await cron(desk, later=HOUR)
    assert (await desk.take()).status_code == 204  # not yet

    await cron(desk, later=2 * HOUR + timedelta(minutes=2))
    again = await desk.take_turn()

    assert again["id"] == turn["id"]
    assert again["resumeSessionId"] == "session-1"
    assert again["prompt"].startswith("You stopped because your plan's limit was reached. It has reset.")
    shown = await view(desk, thread)
    assert (shown["state"], shown["waitingReason"], shown["resumeAt"]) == ("working", None, None)
    await desk.finish(turn["id"], reply="Fixed it.")
    assert (await desk.run(run_id)).status == "succeeded"
    assert (await desk.messages(thread))[-1]["parts"][-1]["text"] == "Fixed it."


@pytest.mark.parametrize("resets_in", [None, timedelta(days=400)])
async def test_a_reset_nobody_knows_is_tried_every_hour(desk: Desk, resets_in: timedelta | None) -> None:
    _, turn, run_id = await working(desk, SESSION)

    await out_of_plan(desk, turn["id"], datetime.now(UTC) + resets_in if resets_in else None)

    resume_at = (await desk.turn(run_id)).resume_at
    assert resume_at is not None
    assert timedelta(minutes=59) < as_utc(resume_at) - datetime.now(UTC) <= HOUR


async def test_a_turn_gives_up_after_eight_tries(desk: Desk) -> None:
    _, turn, run_id = await working(desk, SESSION)
    async with desk.db() as db:
        await db.execute(update(LocalTurn).values(attempts=local_turn_service.MAX_ATTEMPTS))
        await db.commit()

    await out_of_plan(desk, turn["id"], None)

    failed = await desk.run(run_id)
    assert (failed.status, failed.error) == ("failed", "You've hit your limit.")


async def test_with_a_backup_model_nobody_waits_for_the_limit(desk: Desk) -> None:
    await desk.bot(backup_model_id=BACKUP)
    _, turn, run_id = await working(desk, SESSION, EDIT)

    await out_of_plan(desk, turn["id"], datetime.now(UTC) + HOUR)

    assert (await desk.run(run_id)).status == "succeeded"
    told = desk.backup.prompts[0][-1].text
    assert "stopped before it finished (You've hit your limit)" in told
    assert "- Edited app.py: done" in told


async def test_without_a_session_a_turn_that_changed_something_is_not_started_again(desk: Desk) -> None:
    _, turn, run_id = await working(desk, EDIT)

    await out_of_plan(desk, turn["id"], datetime.now(UTC) + HOUR)

    failed = await desk.run(run_id)
    assert failed.status == "failed"
    assert failed.error is not None and failed.error.startswith("You've hit your limit. It had already changed")


async def test_without_a_session_a_turn_that_only_read_starts_over(desk: Desk) -> None:
    _, turn, _ = await working(desk, READ)

    await out_of_plan(desk, turn["id"], None)
    await cron(desk, later=timedelta(minutes=61))
    again = await desk.take_turn()

    assert (again["prompt"], again["resumeSessionId"]) == (turn["prompt"], None)


async def test_an_agent_that_carries_on_hears_what_its_tool_calls_came_to(desk: Desk) -> None:
    await desk.bot(security_level="autonomous")
    _, turn, _ = await working(desk, SESSION)
    body = {"callId": "c1", "name": "demo__send_email", "arguments": EMAIL}
    assert (await desk.post(turn["id"], "tool-calls", body)).json()["status"] == "done"

    await out_of_plan(desk, turn["id"], None)
    await cron(desk, later=timedelta(minutes=61))

    prompt = (await desk.take_turn())["prompt"]
    assert "Don't repeat any of them without looking first" in prompt
    assert '- demo.send_email {"to": "ali@example.com"' in prompt and prompt.count(": done") == 1


async def test_a_call_whose_answer_was_lost_is_unknown_to_the_agent_that_carries_on(desk: Desk) -> None:
    """The email may be out: the agent has to look before it sends another."""
    await desk.bot(security_level="autonomous")
    _, turn, _ = await working(desk, SESSION)
    body = {"callId": "c1", "name": "demo__send_email", "arguments": EMAIL}
    await desk.post(turn["id"], "tool-calls", body)
    async with desk.db() as db:  # the server that sent it died before it saved the answer
        lost = {"status": "started", "result": None, "finished_at": None}
        await db.execute(update(ToolExecution).values(**lost))
        await db.commit()

    await out_of_plan(desk, turn["id"], None)
    await cron(desk, later=timedelta(minutes=61))

    assert "unknown: it started, and nobody can tell whether it was done" in (await desk.take_turn())["prompt"]


async def test_questions_end_when_the_agent_stops_at_its_limit(desk: Desk) -> None:
    """Nobody should approve something whose agent is gone; it asks again when it carries on."""
    _, turn, _ = await working(desk, SESSION)
    await desk.post(turn["id"], "tool-calls", {"callId": "c1", "name": "demo__send_email", "arguments": EMAIL})

    await out_of_plan(desk, turn["id"], None)

    assert (await desk.client.get(f"{desk.org}/approvals")).json() == []


async def test_stopping_a_waiting_run_ends_its_turn(desk: Desk) -> None:
    _, turn, run_id = await working(desk, SESSION)
    await out_of_plan(desk, turn["id"], datetime.now(UTC) + HOUR)

    await desk.client.post(f"{desk.org}/runs/{run_id}/cancel")

    assert (await desk.turn(run_id)).state == "cancelled"
    await cron(desk, later=2 * HOUR)
    assert (await desk.take()).status_code == 204


# A computer that is away


async def test_a_turn_nobody_took_waits_a_day_for_the_computer(desk: Desk) -> None:
    thread = await desk.dm()
    run_id = await desk.send(thread, "Fix the failing test")

    await cron(desk, later=timedelta(minutes=6))

    shown = await view(desk, thread)
    assert (shown["state"], shown["waitingReason"], shown["desktopName"]) == ("queued", "offline", "Ali's PC")
    async with desk.db() as db:  # made ten hours ago
        await db.execute(update(LocalTurn).values(created_at=datetime.now(UTC) - 10 * HOUR))
        await db.commit()
    await desk.take_turn()
    assert (await desk.turn(run_id)).waiting_reason is None


async def test_after_a_day_the_run_fails_saying_why(desk: Desk) -> None:
    run_id = await desk.send(await desk.dm(), "Fix the failing test")
    await cron(desk, later=timedelta(minutes=6))

    await cron(desk, later=24 * HOUR + timedelta(minutes=1))

    failed = await desk.run(run_id)
    assert (failed.status, failed.error_code) == ("failed", "local_agent_unavailable")
    assert failed.error == "Ali's PC didn't pick this up in 24 hours. Is the BotDesk app open?"


# A computer that went quiet


async def test_an_agent_that_was_only_out_of_reach_carries_on(desk: Desk) -> None:
    thread, turn, run_id = await working(desk, SESSION)
    await cron(desk, later=timedelta(minutes=3))
    shown = await view(desk, thread)
    assert (shown["state"], shown["waitingReason"]) == ("interrupted", "lost")

    heard = await desk.send_events(turn["id"])

    assert heard.json() == {"stop": False}
    assert (await view(desk, thread))["state"] == "working"
    assert (await desk.take()).status_code == 204  # never started a second time
    await desk.finish(turn["id"], reply="Fixed it.")
    assert (await desk.run(run_id)).status == "succeeded"


async def test_a_waiting_tool_call_also_brings_an_interrupted_turn_back(desk: Desk) -> None:
    """After a sleep, the app's first word may be about the approval it waits for."""
    _, turn, run_id = await working(desk, SESSION)
    body = {"callId": "c1", "name": "demo__send_email", "arguments": EMAIL}
    await desk.post(turn["id"], "tool-calls", body)
    await cron(desk, later=timedelta(minutes=3))

    asked = await desk.post(turn["id"], "tool-calls", body)

    assert (asked.status_code, asked.json()["waitingFor"]) == (200, "approval")
    assert (await desk.turn(run_id)).state == "working"


async def test_the_time_a_computer_slept_is_not_working_time(desk: Desk) -> None:
    _, turn, run_id = await working(desk, SESSION)
    async with desk.db() as db:
        started, heard = datetime.now(UTC) - 5 * HOUR, datetime.now(UTC) - 5 * HOUR + timedelta(minutes=10)
        await db.execute(update(LocalTurn).values(started_at=started, last_event_at=heard))
        await db.commit()
    await cron(desk)

    await desk.send_events(turn["id"])
    await cron(desk)

    row = await desk.turn(run_id)
    assert row.state == "working" and row.started_at is not None
    assert timedelta(minutes=9) < datetime.now(UTC) - as_utc(row.started_at) < timedelta(minutes=11)


async def test_an_app_that_was_restarted_takes_its_turn_again(desk: Desk) -> None:
    _, turn, run_id = await working(desk, SESSION, EDIT)
    await desk.post(turn["id"], "tool-calls", {"callId": "c1", "name": "demo__send_email", "arguments": EMAIL})
    await cron(desk, later=timedelta(minutes=3))

    await past_the_grace(desk, run_id)
    again = await desk.take_turn()

    assert (again["id"], again["resumeSessionId"]) == (turn["id"], "session-1")
    assert again["prompt"].startswith("You were cut off:")
    assert (await desk.turn(run_id)).attempts == 2
    assert (await desk.client.get(f"{desk.org}/approvals")).json() == []  # its agent is gone


async def test_an_agent_that_says_it_still_runs_is_not_started_twice(desk: Desk) -> None:
    """The computer wakes: the app asks for work and tells about its turns at about the same time."""
    _, turn, run_id = await working(desk, SESSION)
    await cron(desk, later=timedelta(minutes=3))
    await past_the_grace(desk, run_id)

    await desk.send_events(turn["id"])

    assert (await desk.take()).status_code == 204
    assert (await desk.turn(run_id)).attempts == 1


async def test_only_its_own_desktop_takes_an_interrupted_turn(desk: Desk) -> None:
    _, _, run_id = await working(desk, SESSION)
    await cron(desk, later=timedelta(minutes=3))
    await past_the_grace(desk, run_id)
    laptop = await desk.client.post(
        "/api/v1/desktops", json={"name": "Laptop", "platform": "darwin", "appVersion": "1"}
    )
    token = laptop.json()["token"]
    await report(desk.client, token, agent())

    assert (await desk.take(token)).status_code == 204


async def test_a_cut_off_turn_that_changed_something_without_a_session_fails(desk: Desk) -> None:
    _, _, run_id = await working(desk, EDIT)

    await cron(desk, later=timedelta(minutes=3))

    failed = await desk.run(run_id)
    assert failed.status == "failed"
    assert failed.error is not None and failed.error.startswith("Lost contact with Ali's PC. It had already changed")


async def test_a_backup_takes_a_cut_off_turn_after_five_minutes(desk: Desk) -> None:
    await desk.bot(backup_model_id=BACKUP)
    _, _, run_id = await working(desk, SESSION, READ)

    await cron(desk, later=timedelta(minutes=3))
    assert (await desk.turn(run_id)).state == "interrupted"
    await cron(desk, later=timedelta(minutes=6))

    assert (await desk.run(run_id)).status == "succeeded"


async def test_a_backup_waits_when_the_agent_had_changed_something(desk: Desk) -> None:
    await desk.bot(backup_model_id=BACKUP)
    _, _, run_id = await working(desk, SESSION, EDIT)
    await cron(desk, later=timedelta(minutes=3))

    await cron(desk, later=5 * HOUR)
    assert (await desk.turn(run_id)).state == "interrupted"
    await cron(desk, later=25 * HOUR)

    assert (await desk.run(run_id)).status == "succeeded"
    assert "- Edited app.py: done" in desk.backup.prompts[0][-1].text


async def test_unlinking_the_computer_ends_a_turn_that_waits(desk: Desk) -> None:
    _, turn, run_id = await working(desk, SESSION)
    await out_of_plan(desk, turn["id"], datetime.now(UTC) + HOUR)

    await desk.client.delete(f"/api/v1/desktops/{desk.desktop['id']}")
    await desk.idle()

    failed = await desk.run(run_id)
    assert (failed.status, failed.error) == ("failed", "Ali's PC was unlinked.")


# Another model


async def _switch(desk: Desk, run_id: uuid.UUID, model_id: str) -> Any:
    answer = await desk.client.post(f"{desk.org}/runs/{run_id}/local-turn/switch", json={"modelId": model_id})
    await desk.idle()
    return answer


async def test_another_agent_takes_the_same_turn_and_hears_what_was_done(desk: Desk) -> None:
    _, turn, run_id = await working(desk, SESSION, EDIT)
    await out_of_plan(desk, turn["id"], datetime.now(UTC) + HOUR)
    await report(desk.client, desk.token, agent(), agent("codex", name="Codex", models=[("default", "Default")]))

    switched = await _switch(desk, run_id, "desktop:codex/default")

    assert switched.status_code == 200, switched.text
    assert (switched.json()["localTurn"]["state"], switched.json()["localTurn"]["agent"]) == ("queued", "codex")
    again = await desk.take_turn()
    assert (again["id"], again["agent"], again["resumeSessionId"]) == (turn["id"], "codex", None)
    assert again["prompt"].startswith(turn["prompt"]) and "- Edited app.py: done" in again["prompt"]


async def test_an_api_model_does_the_rest_of_the_run(desk: Desk) -> None:
    thread, turn, run_id = await working(desk, SESSION, EDIT)
    await out_of_plan(desk, turn["id"], datetime.now(UTC) + HOUR)
    async with desk.db() as db:
        usable = await _connected_model(desk, db)

    switched = await _switch(desk, run_id, usable)

    assert switched.status_code == 200, switched.text
    assert (await desk.run(run_id)).status == "succeeded"
    assert (await desk.messages(thread))[-1]["parts"][-1]["text"] == "Done."
    assert "- Edited app.py: done" in desk.backup.prompts[0][-1].text


async def _connected_model(desk: Desk, _db: Any) -> str:
    return BACKUP


async def test_only_who_asked_may_switch_and_only_while_it_waits(desk: Desk) -> None:
    _, turn, run_id = await working(desk, SESSION)
    busy = await _switch(desk, run_id, "desktop:claude-code/sonnet")
    await out_of_plan(desk, turn["id"], datetime.now(UTC) + HOUR)
    missing = await _switch(desk, run_id, "desktop:opencode/default")
    unknown = await _switch(desk, run_id, "desktop:made-up/default")
    await desk.as_member("sara@acme.dev")
    sara = await _switch(desk, run_id, "desktop:claude-code/sonnet")

    assert (busy.status_code, busy.json()["detail"]) == (409, "This isn't waiting any more.")
    assert missing.status_code == 409 and missing.json()["detail"].startswith("OpenCode isn't ready on any")
    assert unknown.status_code == 400
    assert sara.status_code in (403, 404)  # Ali's own chat: she can't even see it
    assert (await desk.turn(run_id)).state == "waiting_limit"


# The app's words


async def test_a_session_id_the_app_could_not_pass_back_is_not_kept(desk: Desk) -> None:
    _, _, run_id = await working(desk, {"type": "session", "id": "$(rm -rf /)"})

    assert (await desk.turn(run_id)).agent_session_id is None


async def test_each_change_is_told_to_the_chat(desk: Desk) -> None:
    _, turn, run_id = await working(desk, SESSION)
    await out_of_plan(desk, turn["id"], None)
    await cron(desk, later=timedelta(minutes=61))
    await desk.take_turn()

    async with desk.db() as db:
        rows = await db.scalars(
            select(RunEvent)
            .where(RunEvent.run_id == run_id, RunEvent.kind == "local_turn_updated")
            .order_by(RunEvent.id)
        )
        states = [row.payload["turn"]["state"] for row in rows]
    assert states == ["queued", "working", "waiting_limit", "queued", "working"]


async def test_another_desktops_token_moves_nothing(desk: Desk) -> None:
    _, turn, run_id = await working(desk, SESSION)
    await cron(desk, later=timedelta(minutes=3))
    laptop = await desk.client.post(
        "/api/v1/desktops", json={"name": "Laptop", "platform": "darwin", "appVersion": "1"}
    )
    token = laptop.json()["token"]

    answer = await desk.client.post(f"{DESKTOP}/turns/{turn['id']}/events", json={"events": []}, headers=bearer(token))

    assert answer.status_code == 404
    assert (await desk.turn(run_id)).state == "interrupted"
