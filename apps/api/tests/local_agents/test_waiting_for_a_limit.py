"""A plan's limit is reached in the middle of a turn (ADR 0040): the turn waits for the reset and goes on in the
agent's own session, says how long, asks before it takes a third of someone's windows, and repeats nothing."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import update

from src.core.database import as_utc
from src.models import LocalTurn, Run, ToolExecution
from tests.local_agents.conftest import BACKUP, Desk
from tests.local_agents.test_local_tools import outbox
from tests.local_agents.waiting import (
    EDIT,
    EMAIL,
    HOUR,
    MINUTE,
    READ,
    RUN_TESTS,
    SEND,
    SESSION,
    answer,
    cron,
    out_of_plan,
    view,
    working,
)


async def test_a_turn_waits_for_the_reset_then_goes_on_in_its_own_session(desk: Desk) -> None:
    thread, turn, run_id = await working(desk, SESSION, {"type": "text", "text": "Looking at it."}, EDIT)
    resets = datetime.now(UTC) + 2 * HOUR

    await out_of_plan(desk, turn["id"], resets)

    assert (await desk.run(run_id)).status == "waiting_desktop"
    shown = await view(desk, thread)
    assert (shown["state"], shown["waitingReason"], shown["limitsUsed"]) == ("waiting_limit", "limit", 1)
    assert datetime.fromisoformat(shown["resumeAt"]) - resets == MINUTE
    assert shown["waitingSince"] and shown["requesterId"]
    await cron(desk, later=HOUR)
    assert (await desk.take(running=[])).status_code == 204  # not yet

    await cron(desk, later=2 * HOUR + 2 * MINUTE)
    again = await desk.take_turn(running=[])

    assert (again["id"], again["resumeSessionId"], again["continues"]) == (turn["id"], "session-1", True)
    assert "Look at what you already did, then carry on" in again["prompt"]
    assert "Fix the failing test" not in again["prompt"]  # its session has read that
    shown = await view(desk, thread)
    assert (shown["state"], shown["waitingReason"], shown["resumeAt"]) == ("working", None, None)
    await desk.finish(turn["id"], reply="Fixed it.")
    assert (await desk.run(run_id)).status == "succeeded"
    reply = (await desk.messages(thread))[-1]["parts"]
    assert reply[-1]["text"] == "Fixed it."
    [waited] = [part for part in reply if part["type"] == "waited"]
    assert waited["waits"] == [
        {"reason": "limit", "agent": "claude-code", "agentName": "Claude Code", "desktopName": "Ali's PC"}
    ]
    assert waited["requesterId"] == shown["requesterId"]


@pytest.mark.parametrize("resets_in", [None, timedelta(days=400)])
async def test_a_reset_nobody_knows_is_said_as_unknown_and_tried_every_hour(
    desk: Desk, resets_in: timedelta | None
) -> None:
    thread, turn, run_id = await working(desk, SESSION)

    await out_of_plan(desk, turn["id"], datetime.now(UTC) + resets_in if resets_in else None)

    shown = await view(desk, thread)
    assert (shown["waitingReason"], shown["resumeAt"]) == ("limit", None)
    await cron(desk, later=59 * MINUTE)
    assert (await desk.turn(run_id)).state == "waiting_limit"
    await cron(desk, later=61 * MINUTE)
    assert (await desk.turn(run_id)).state == "queued"


async def test_a_try_that_only_hears_the_limit_is_still_reached_is_the_same_wait(desk: Desk) -> None:
    """Three tries in the first hours aren't three windows, and people see one wait."""
    thread, turn, run_id = await working(desk, SESSION)
    await out_of_plan(desk, turn["id"])
    since = (await view(desk, thread))["waitingSince"]

    for _ in range(3):
        async with desk.db() as db:  # the hour is over
            await db.execute(update(LocalTurn).values(resume_at=datetime.now(UTC) - MINUTE))
            await db.commit()
        await cron(desk)
        await desk.take_turn(running=[])
        await out_of_plan(desk, turn["id"])

    shown = await view(desk, thread)
    assert (shown["waitingReason"], shown["limitsUsed"]) == ("limit", 1)
    moved = datetime.fromisoformat(shown["waitingSince"]) - datetime.fromisoformat(since)
    assert abs(moved) < timedelta(seconds=10)
    async with desk.db() as db:  # a day later it still is
        long_ago = [{"reason": "limit", "agent": "claude-code", "desktopId": None, "seconds": 25 * 3600}]
        await db.execute(update(LocalTurn).values(state="queued", waiting_reason=None, waiting_since=None))
        await db.execute(update(LocalTurn).values(waited=long_ago))
        await db.commit()
    await desk.take_turn(running=[])
    await out_of_plan(desk, turn["id"])

    failed = await desk.run(run_id)
    assert (failed.status, failed.error) == ("failed", "Claude Code's limit was still reached 25 hours later.")


async def test_a_reset_that_is_always_past_is_tried_less_and_less_often(desk: Desk) -> None:
    """An agent whose clock (or answer) is wrong: not a new process on Ali's PC every five minutes for a week."""
    thread, turn, run_id = await working(desk, SESSION)
    tried_after = []
    for _ in range(6):
        await out_of_plan(desk, turn["id"], datetime.now(UTC) - HOUR)
        waits = await desk.turn(run_id)
        assert waits.resume_at is not None
        minutes = round((as_utc(waits.resume_at) - datetime.now(UTC)) / MINUTE)
        tried_after.append(minutes)
        await cron(desk, later=(minutes + 1) * MINUTE)
        await desk.take_turn(running=[])

    assert tried_after == [1, 5, 15, 60, 60, 60]
    assert (await desk.turn(run_id)).limits_used == 1
    await desk.finish(turn["id"], reply="Done after all.")
    [waited] = [part for part in (await desk.messages(thread))[-1]["parts"] if part["type"] == "waited"]
    assert [wait["reason"] for wait in waited["waits"]] == ["limit"]
    assert round(waited["seconds"] / 60) == sum(tried_after) + len(tried_after)  # one wait, all of its time


async def test_an_app_that_cant_go_on_with_a_turn_fails_it_at_the_limit_as_before(desk: Desk) -> None:
    run_id = await desk.send(await desk.dm(), "Fix the failing test")
    turn = await desk.take_turn()  # 0.2.1: it would never get the turn again

    await out_of_plan(desk, turn["id"], datetime.now(UTC) + HOUR)

    failed = await desk.run(run_id)
    assert (failed.status, failed.error) == ("failed", "You've hit your limit.")


async def _use_up_windows(desk: Desk, turn_id: str, windows: int) -> None:
    """Each time it works for ten minutes, then the plan is used up."""
    for used in range(1, windows + 1):
        async with desk.db() as db:
            then = datetime.now(UTC) - 10 * MINUTE
            await db.execute(update(LocalTurn).values(started_at=then))
            await db.commit()
        await out_of_plan(desk, turn_id, datetime.now(UTC) + HOUR)
        if used < windows:
            await cron(desk, later=2 * HOUR)
            await desk.take_turn(running=[])


async def test_it_asks_before_it_takes_a_third_window(desk: Desk) -> None:
    thread, turn, run_id = await working(desk, SESSION)

    await _use_up_windows(desk, turn["id"], 3)

    shown = await view(desk, thread)
    assert (shown["state"], shown["waitingReason"], shown["limitsUsed"]) == ("waiting_limit", "ask", 3)
    assert shown["resumeAt"] is not None
    await cron(desk, later=2 * HOUR)
    assert (await desk.turn(run_id)).state == "waiting_limit"  # it has reset, but nobody said yes

    answered = await desk.client.post(f"{desk.org}/runs/{run_id}/local-turn/carry-on")

    assert answered.status_code == 200, answered.text
    assert answered.json()["localTurn"]["waitingReason"] == "limit"  # until the reset
    assert (await desk.client.post(f"{desk.org}/runs/{run_id}/local-turn/carry-on")).status_code == 409
    await cron(desk, later=2 * HOUR)
    assert (await desk.take_turn(running=[]))["continues"] is True
    await _use_up_windows(desk, turn["id"], 1)
    assert (await view(desk, thread))["waitingReason"] == "ask"  # and again before the next one


async def test_only_whoever_asked_says_whether_it_carries_on(desk: Desk) -> None:
    _, turn, run_id = await working(desk, SESSION)
    await _use_up_windows(desk, turn["id"], 3)
    async with desk.db() as db:  # someone else's request, in a chat Ali sees
        sara = (await desk.client.get(f"{desk.org}/members")).json()
        other = next(m for m in sara if m["email"] != "ali@acme.dev")
        await db.execute(update(Run).values(requester_id=uuid.UUID(other["id"])))
        await db.commit()

    refused = await desk.client.post(f"{desk.org}/runs/{run_id}/local-turn/carry-on")

    assert refused.status_code == 403


async def test_a_question_whether_to_carry_on_that_nobody_answers_ends_it(desk: Desk) -> None:
    _, turn, run_id = await working(desk, SESSION)
    await _use_up_windows(desk, turn["id"], 3)

    await cron(desk, later=73 * HOUR)

    failed = await desk.run(run_id)
    assert failed.error == "Claude Code's limit was reached 3 times, and nobody said whether to carry on."


async def test_with_a_backup_model_nobody_waits_and_it_hears_what_was_done(desk: Desk) -> None:
    await desk.bot(backup_model_id=BACKUP)
    _, turn, run_id = await working(desk, SESSION, EDIT)

    await out_of_plan(desk, turn["id"], datetime.now(UTC) + HOUR)

    assert (await desk.run(run_id)).status == "succeeded"
    told = desk.backup.prompts[0][-1].text
    assert "stopped before it finished (You've hit your limit.)" in told
    assert "- Edited app.py: done" in told


async def test_a_backup_model_set_while_it_waits_is_used(desk: Desk) -> None:
    _, turn, run_id = await working(desk, SESSION, EDIT)
    await out_of_plan(desk, turn["id"], datetime.now(UTC) + HOUR)
    await cron(desk, later=2 * HOUR)
    await desk.take_turn(running=[])
    await desk.bot(backup_model_id=BACKUP)

    await out_of_plan(desk, turn["id"], datetime.now(UTC) + HOUR)

    assert (await desk.run(run_id)).status == "succeeded"
    assert "- Edited app.py: done" in desk.backup.prompts[0][-1].text


async def test_without_a_session_a_turn_that_changed_something_is_not_started_again(desk: Desk) -> None:
    _, turn, run_id = await working(desk, EDIT)

    await out_of_plan(desk, turn["id"], datetime.now(UTC) + HOUR)

    failed = await desk.run(run_id)
    assert failed.status == "failed" and failed.error is not None
    assert "It had already changed things, so it won't be started again by itself." in failed.error


async def test_without_a_session_a_turn_that_only_read_starts_over(desk: Desk) -> None:
    _, turn, _ = await working(desk, READ)

    await out_of_plan(desk, turn["id"])
    await cron(desk, later=61 * MINUTE)
    again = await desk.take_turn(running=[])

    assert (again["prompt"], again["resumeSessionId"], again["continues"]) == (turn["prompt"], None, False)


# Nothing twice


async def test_a_call_made_before_the_limit_is_not_made_again(desk: Desk) -> None:
    await desk.bot(security_level="autonomous")
    _, turn, _ = await working(desk, SESSION)
    assert (await desk.post(turn["id"], "tool-calls", SEND)).json()["status"] == "done"
    await out_of_plan(desk, turn["id"])
    await cron(desk, later=61 * MINUTE)

    prompt = (await desk.take_turn(running=[]))["prompt"]
    assert "Don't repeat any of it without looking first" in prompt
    assert '- demo.send_email {"to": "ali@example.com"' in prompt and prompt.count(": done") == 1

    # It does it again all the same: a new process has new call ids.
    repeated = {**SEND, "callId": "c2"}
    for _ in range(2):  # and asks twice, as after a lost answer
        told = (await desk.post(turn["id"], "tool-calls", repeated)).json()
        assert told["status"] == "done" and "it wasn't made again" in told["text"]
    assert len(outbox(desk)) == 1

    meant = (await desk.post(turn["id"], "tool-calls", {**SEND, "callId": "c3"})).json()
    assert "wasn't made again" not in meant["text"]
    assert len(outbox(desk)) == 2


async def test_a_call_whose_answer_was_lost_is_unknown_to_the_agent_that_goes_on(desk: Desk) -> None:
    """The email may be out: the agent has to look before it sends another."""
    await desk.bot(security_level="autonomous")
    _, turn, run_id = await working(desk, SESSION)
    await desk.post(turn["id"], "tool-calls", SEND)
    async with desk.db() as db:  # the server that sent it died before it saved the answer
        lost = {"status": "started", "result": None, "finished_at": None}
        await db.execute(update(ToolExecution).values(**lost, started_at=datetime.now(UTC) - 20 * MINUTE))
        await db.commit()
    await out_of_plan(desk, turn["id"])
    await cron(desk, later=61 * MINUTE)

    assert "It isn't known whether this was done." in (await desk.take_turn(running=[]))["prompt"]
    told = (await desk.post(turn["id"], "tool-calls", {**SEND, "callId": "c2"})).json()
    assert told["isError"] and "It isn't known whether this was done." in told["text"]
    assert len(outbox(desk)) == 1
    assert (await desk.turn(run_id)).state == "working"


async def test_a_question_answered_during_the_wait_counts(desk: Desk) -> None:
    """The email is approved while the plan is used up: it goes out then, once, and the agent hears so."""
    _, turn, run_id = await working(desk, SESSION)
    await desk.post(turn["id"], "tool-calls", SEND)
    await out_of_plan(desk, turn["id"], datetime.now(UTC) + HOUR)
    assert outbox(desk) == []

    await answer(desk)

    assert len(outbox(desk)) == 1
    assert (await desk.turn(run_id)).state == "waiting_limit"
    await cron(desk, later=2 * HOUR)
    assert ": done" in (await desk.take_turn(running=[]))["prompt"]
    await desk.post(turn["id"], "tool-calls", {**SEND, "callId": "c2"})
    assert len(outbox(desk)) == 1


async def test_a_question_nobody_answered_by_the_reset_is_waited_for_without_an_agent(desk: Desk) -> None:
    thread, turn, run_id = await working(desk, SESSION)
    await desk.post(turn["id"], "permissions", RUN_TESTS)
    await out_of_plan(desk, turn["id"], datetime.now(UTC) + HOUR)

    await cron(desk, later=2 * HOUR)
    shown = await view(desk, thread)
    assert (shown["state"], shown["waitingReason"]) == ("parked", "approval")
    assert (await desk.take(running=[])).status_code == 204

    await answer(desk)

    prompt = (await desk.take_turn(running=[]))["prompt"]
    assert 'You asked: Bash {"command": "pytest"}: allowed. Do it if it\'s still needed' in prompt
    again = {**RUN_TESTS, "requestId": "r9"}
    for _ in range(2):
        assert (await desk.post(turn["id"], "permissions", again)).json()["decision"] == "allow"
    once_more = {**RUN_TESTS, "requestId": "r10"}
    assert (await desk.post(turn["id"], "permissions", once_more)).json()["decision"] == "pending"
    assert (await desk.turn(run_id)).state == "working"


# What it knows, what it costs, and Stop


async def test_the_time_it_waited_doesnt_count_and_what_it_worked_does(desk: Desk) -> None:
    _, turn, run_id = await working(desk, SESSION)
    async with desk.db() as db:
        await db.execute(update(LocalTurn).values(started_at=datetime.now(UTC) - 50 * MINUTE))
        await db.commit()
    await out_of_plan(desk, turn["id"], datetime.now(UTC) + HOUR)
    await cron(desk, later=2 * HOUR)

    again = await desk.take_turn(running=[])

    assert turn["maxSeconds"] == 3600
    assert 9 * 60 < again["maxSeconds"] <= 10 * 60
    async with desk.db() as db:
        now = datetime.now(UTC)
        await db.execute(update(LocalTurn).values(started_at=now - 13 * MINUTE, last_event_at=now))
        await db.commit()
    await cron(desk)
    assert (await desk.run(run_id)).error == "Claude Code on Ali's PC ran past its 60 minutes limit."


async def test_what_was_read_before_the_limit_still_counts_after_it(desk: Desk) -> None:
    """ADR 0042: an address could carry it out, so it asks."""
    await desk.bot(security_level="autonomous")
    _, turn, run_id = await working(desk, SESSION, READ)
    async with desk.db() as db:
        await db.execute(update(Run).where(Run.id == run_id).values(tainted=True))
        await db.commit()
    await out_of_plan(desk, turn["id"])
    await cron(desk, later=61 * MINUTE)
    await desk.take_turn(running=[])

    fetch = {**RUN_TESTS, "requestId": "r2", "kind": "fetch", "tool": "WebFetch", "input": {"url": "https://x.dev"}}
    assert (await desk.post(turn["id"], "permissions", fetch)).json()["decision"] == "pending"
    assert (await desk.turn(run_id)).has_read and (await desk.run(run_id)).tainted


async def test_a_run_that_waits_can_be_stopped(desk: Desk) -> None:
    thread, turn, run_id = await working(desk, SESSION)
    await desk.post(turn["id"], "tool-calls", {**SEND, "arguments": EMAIL})
    await out_of_plan(desk, turn["id"], datetime.now(UTC) + HOUR)

    await desk.client.post(f"{desk.org}/runs/{run_id}/cancel")

    assert (await desk.turn(run_id)).state == "cancelled"
    assert (await desk.client.get(f"{desk.org}/approvals", params={"status": "pending"})).json() == []
    await cron(desk, later=2 * HOUR)
    assert (await desk.take(running=[])).status_code == 204
    assert (await desk.client.get(f"{thread}/runs", params={"active": True})).json()["runs"] == []
    assert outbox(desk) == []


async def test_a_limit_reached_while_it_is_being_stopped_starts_no_wait(desk: Desk) -> None:
    _, turn, run_id = await working(desk, SESSION)
    async with desk.db() as db:  # Stop was pressed, and the run is about to end
        await db.execute(update(Run).values(stop_requested=True))
        await db.commit()

    await out_of_plan(desk, turn["id"], datetime.now(UTC) + HOUR)
    await desk.idle()

    assert (await desk.turn(run_id)).state == "failed"
    await cron(desk, later=2 * HOUR)
    assert (await desk.take(running=[])).status_code == 204


async def test_a_waiting_run_holds_no_job(desk: Desk) -> None:
    _, turn, run_id = await working(desk, SESSION)
    await out_of_plan(desk, turn["id"], datetime.now(UTC) + 5 * HOUR)

    await desk.idle()  # nothing is queued or running for it
    await desk.app.state.runs.pick_up_stuck_runs()
    await desk.idle()

    waiting = await desk.turn(run_id)
    assert waiting.state == "waiting_limit" and as_utc(waiting.resume_at or datetime.now(UTC)) > datetime.now(UTC)
