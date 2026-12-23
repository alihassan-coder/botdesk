"""A local agent that only waits, for a person or a teammate, doesn't have to keep its process for that
(ADR 0040): after a few minutes the app is asked to end it, and the turn goes on in its session with the answer."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, update

from src.jobs.queue import JobEnv
from src.jobs.tasks import expire_approvals
from src.models import Approval, LocalTurn, Membership, ToolExecution
from tests.local_agents.conftest import Desk
from tests.local_agents.test_local_tools import outbox
from tests.local_agents.waiting import (
    HOUR,
    MINUTE,
    RUN_TESTS,
    SEND,
    SESSION,
    answer,
    cron,
    view,
    working,
)

PARKED = {"type": "parked"}
HANDOFF = {"callId": "h1", "name": "team__handoff", "arguments": {"bot": "@sales", "task": "Draft the email"}}


async def asked_long_ago(desk: Desk, ago: timedelta = 6 * MINUTE) -> None:
    async with desk.db() as db:
        then = datetime.now(UTC) - ago
        await db.execute(update(Approval).values(created_at=then))
        await db.execute(update(ToolExecution).values(created_at=then))
        await db.execute(update(LocalTurn).values(taken_at=then, started_at=then))
        await db.commit()


async def parks(desk: Desk, ask: str, body: dict[str, Any]) -> tuple[str, dict[str, Any], uuid.UUID]:
    """The agent asks, nobody answers for six minutes, and the app ends it."""
    thread, turn, run_id = await working(desk, SESSION)
    assert (await desk.post(turn["id"], ask, body)).json()["park"] is False
    await asked_long_ago(desk)
    assert (await desk.post(turn["id"], ask, body)).json()["park"] is True
    assert (await desk.send_events(turn["id"], PARKED)).json() == {"stop": False}
    await desk.idle()
    return thread, turn, run_id


async def test_a_question_that_waits_long_ends_the_agent_and_the_yes_reaches_it_later(desk: Desk) -> None:
    thread, turn, run_id = await parks(desk, "permissions", RUN_TESTS)

    shown = await view(desk, thread)
    assert (shown["state"], shown["waitingReason"]) == ("parked", "approval")
    await cron(desk, later=20 * HOUR)
    assert (await desk.take(running=[])).status_code == 204
    await answer(desk)

    again = await desk.take_turn(running=[])
    assert (again["id"], again["continues"], again["resumeSessionId"]) == (turn["id"], True, "session-1")
    assert 'You asked: Bash {"command": "pytest"}: allowed' in again["prompt"]
    asked = await desk.post(turn["id"], "permissions", {**RUN_TESTS, "requestId": "r2"})
    assert asked.json()["decision"] == "allow"
    await desk.finish(turn["id"], reply="The tests pass.")
    parts = (await desk.messages(thread))[-1]["parts"]
    assert (await desk.run(run_id)).status == "succeeded"
    assert not [part for part in parts if part["type"] == "waited"]  # its card says when it was answered


async def test_a_no_reaches_it_too_with_what_was_wrong(desk: Desk) -> None:
    _, turn, _ = await parks(desk, "permissions", RUN_TESTS)

    await answer(desk, approve=False)

    assert "a person said no, so don't do it" in (await desk.take_turn(running=[]))["prompt"]
    asked = await desk.post(turn["id"], "permissions", {**RUN_TESTS, "requestId": "r2"})
    assert (asked.json()["decision"], asked.json()["message"]) == ("deny", "Denied by Ali.")


async def test_a_question_nobody_answers_in_time_counts_as_no(desk: Desk) -> None:
    await parks(desk, "permissions", RUN_TESTS)
    async with desk.db() as db:
        await db.execute(update(Approval).values(expires_at=datetime.now(UTC) - MINUTE))
        await db.commit()
    runs = desk.app.state.runs

    await expire_approvals(JobEnv(runs, runs.queue, runs.sessionmaker, runs.settings), 0)
    await cron(desk)

    assert "not allowed, so don't do it" in (await desk.take_turn(running=[]))["prompt"]


async def test_an_approved_call_is_made_without_an_agent_and_only_once(desk: Desk) -> None:
    _, turn, run_id = await parks(desk, "tool-calls", SEND)

    await answer(desk)
    await cron(desk)  # and again, as after a crash
    await cron(desk)

    assert len(outbox(desk)) == 1
    prompt = (await desk.take_turn(running=[]))["prompt"]
    assert "demo.send_email" in prompt and ": done" in prompt
    told = (await desk.post(turn["id"], "tool-calls", {**SEND, "callId": "c2"})).json()
    assert "it wasn't made again" in told["text"]
    assert len(outbox(desk)) == 1
    assert (await desk.turn(run_id)).state == "working"


async def test_a_job_that_was_lost_is_made_up_for_by_the_cron(desk: Desk) -> None:
    await parks(desk, "tool-calls", SEND)
    runs = desk.app.state.runs
    runs.enabled = False  # the decision is saved, and its job isn't
    await answer(desk)
    assert outbox(desk) == []
    runs.enabled = True

    await cron(desk)

    assert len(outbox(desk)) == 1
    assert (await desk.take(running=[])).status_code == 200


async def test_a_call_whose_maker_died_is_never_made_again(desk: Desk) -> None:
    """The server claimed the approved call, and died: nobody can tell whether the email went out."""
    _, _, run_id = await parks(desk, "tool-calls", SEND)
    runs = desk.app.state.runs
    runs.enabled = False
    await answer(desk)
    runs.enabled = True
    async with desk.db() as db:
        started = {"status": "started", "started_at": datetime.now(UTC)}
        await db.execute(update(ToolExecution).values(**started))
        await db.commit()

    await cron(desk)
    assert (await desk.turn(run_id)).state == "parked"  # it may still be going
    async with desk.db() as db:
        await db.execute(update(ToolExecution).values(started_at=datetime.now(UTC) - 16 * MINUTE))
        await db.commit()
    await cron(desk)

    assert "It isn't known whether this was done." in (await desk.take_turn(running=[]))["prompt"]
    assert outbox(desk) == []


async def test_nothing_is_done_in_the_name_of_someone_who_left(desk: Desk) -> None:
    _, _, run_id = await parks(desk, "tool-calls", SEND)
    runs = desk.app.state.runs
    runs.enabled = False
    await answer(desk)
    runs.enabled = True
    async with desk.db() as db:
        await db.execute(delete(Membership).where(Membership.role == "owner"))
        await db.commit()

    await cron(desk)
    await desk.idle()

    assert outbox(desk) == []
    ended = await desk.run(run_id)
    assert (ended.status, ended.error) == (
        "failed",
        "Whoever asked for this isn't in this chat any more, so it stopped.",
    )


async def test_while_its_approved_call_is_made_it_waits_for_that_and_not_for_a_teammate(desk: Desk) -> None:
    thread, _, run_id = await parks(desk, "tool-calls", SEND)

    await answer(desk)

    assert len(outbox(desk)) == 1
    events = await desk.events(run_id, "local_turn_updated")
    waits = [event["turn"]["waitingReason"] for _, event in events if event["turn"]["state"] == "parked"]
    assert waits == ["approval", "call"]
    assert (await view(desk, thread))["state"] == "queued"


async def test_an_answer_that_came_while_the_agent_was_ending_isnt_lost(desk: Desk) -> None:
    _, turn, _ = await working(desk, SESSION)
    await desk.post(turn["id"], "permissions", RUN_TESTS)
    await asked_long_ago(desk)
    assert (await desk.post(turn["id"], "permissions", RUN_TESTS)).json()["park"] is True
    await answer(desk)

    await desk.send_events(turn["id"], PARKED)
    await desk.idle()

    assert "allowed. Do it if it's still needed" in (await desk.take_turn(running=[]))["prompt"]


async def test_a_teammate_that_works_long_ends_the_agent_and_its_answer_wakes_it(desk: Desk) -> None:
    await desk.sales()
    runs = desk.app.state.runs
    thread, turn, run_id = await working(desk, SESSION)
    runs.enabled = False  # the teammate hasn't begun
    waits = (await desk.post(turn["id"], "tool-calls", HANDOFF)).json()
    assert (waits["waitingFor"], waits["park"]) == ("teammate", False)
    await asked_long_ago(desk)
    assert (await desk.post(turn["id"], "tool-calls", HANDOFF)).json()["park"] is True
    runs.enabled = True
    await desk.send_events(turn["id"], PARKED)
    await desk.idle()
    shown = await view(desk, thread)
    assert (shown["state"], shown["waitingReason"]) == ("parked", "teammate")

    await runs.pick_up_stuck_runs()  # the teammate does its work
    await desk.idle()

    prompt = (await desk.take_turn(running=[]))["prompt"]
    assert "team.handoff" in prompt and "done, with this answer: Done." in prompt
    told = (await desk.post(turn["id"], "tool-calls", {**HANDOFF, "callId": "h2"})).json()
    assert told["status"] == "done" and "it wasn't made again" in told["text"]
    assert (await desk.turn(run_id)).state == "working"


async def test_an_app_that_couldnt_go_on_is_never_asked_to_end_its_agent(desk: Desk) -> None:
    await desk.send(await desk.dm(), "Fix the failing test")
    old_app = await desk.take_turn()
    await desk.post(old_app["id"], "permissions", RUN_TESTS)
    await asked_long_ago(desk, HOUR)
    assert (await desk.post(old_app["id"], "permissions", RUN_TESTS)).json()["park"] is False


async def test_a_parked_turn_can_be_stopped(desk: Desk) -> None:
    _, _, run_id = await parks(desk, "tool-calls", SEND)

    await desk.client.post(f"{desk.org}/runs/{run_id}/cancel")

    assert (await desk.turn(run_id)).state == "cancelled"
    assert (await desk.client.get(f"{desk.org}/approvals", params={"status": "pending"})).json() == []
    await cron(desk)
    assert outbox(desk) == []
