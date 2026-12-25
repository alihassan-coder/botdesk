"""The computer is away, or goes quiet in the middle of a turn (ADR 0040): the turn waits for it and carries on,
in the same agent or, when that's gone, in its session. Wherever the cut came, nothing is done twice, two
desktops never work on one turn, and an app from before all this keeps working as it did."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import update

from src.models import LocalTurn, ToolExecution
from tests.local_agents.conftest import BACKUP, Desk
from tests.local_agents.desktops import DESKTOP, bearer, ready_desktop
from tests.local_agents.test_local_tools import calls, outbox
from tests.local_agents.waiting import (
    EDIT,
    HOUR,
    MINUTE,
    READ,
    RUN_TESTS,
    SEND,
    SESSION,
    answer,
    app_closed,
    cron,
    view,
    working,
)
from tests.support.jobs import jobs_held

GOES_QUIET = timedelta(seconds=125)


# Nobody takes it


async def test_a_turn_waits_a_day_for_a_computer_that_is_off(desk: Desk) -> None:
    thread = await desk.dm()
    run_id = await desk.send(thread, "Fix the failing test")

    await cron(desk, later=4 * MINUTE)
    assert (await view(desk, thread))["waitingReason"] is None  # it may just take a moment
    await cron(desk, later=6 * MINUTE)

    shown = await view(desk, thread)
    assert (shown["state"], shown["waitingReason"], shown["resumeAt"]) == ("queued", "offline", None)
    assert shown["desktopName"] == "Ali's PC"
    await cron(desk, later=23 * HOUR)
    turn = await desk.take_turn(running=[])  # it's on again
    await desk.finish(turn["id"], reply="Fixed it.")
    reply = (await desk.messages(thread))[-1]["parts"]
    assert (await desk.run(run_id)).status == "succeeded"
    assert [part["waits"][0]["reason"] for part in reply if part["type"] == "waited"] == ["offline"]


async def test_after_a_day_it_gives_up_and_says_why(desk: Desk) -> None:
    run_id = await desk.send(await desk.dm(), "Fix the failing test")

    await cron(desk, later=24 * HOUR + MINUTE)

    failed = await desk.run(run_id)
    assert (failed.status, failed.error_code) == ("failed", "local_agent_unavailable")
    assert failed.error == "Ali's PC didn't pick this up in 24 hours. Is the BotDesk app open?"
    assert (await desk.take(running=[])).status_code == 204


async def test_with_a_backup_model_the_backup_answers_after_five_minutes(desk: Desk) -> None:
    await desk.bot(backup_model_id=BACKUP)
    run_id = await desk.send(await desk.dm(), "Fix the failing test")

    await cron(desk, later=6 * MINUTE)

    assert (await desk.run(run_id)).status == "succeeded"


async def test_the_app_people_have_now_also_finds_the_turn_when_the_computer_is_back(desk: Desk) -> None:
    run_id = await desk.send(await desk.dm(), "Fix the failing test")
    await cron(desk, later=3 * HOUR)

    turn = await desk.take_turn()  # 0.2.1: it says nothing about the turns it runs

    await desk.finish(turn["id"], reply="Fixed it.")
    assert (await desk.run(run_id)).status == "succeeded"


# It goes quiet, and the same agent is back


async def test_a_turn_that_went_quiet_carries_on_when_its_desktop_calls_again(desk: Desk) -> None:
    thread, turn, run_id = await working(desk, SESSION)

    await cron(desk, later=GOES_QUIET)

    shown = await view(desk, thread)
    assert (shown["state"], shown["waitingReason"]) == ("interrupted", "lost")
    assert (await desk.run(run_id)).status == "waiting_desktop"
    assert (await desk.take(running=[turn["id"]])).status_code == 204  # its agent still runs
    back = await desk.send_events(turn["id"], {"type": "text", "text": "Still here."})
    assert back.json() == {"stop": False}
    shown = await view(desk, thread)
    assert (shown["state"], shown["waitingReason"]) == ("working", None)
    await desk.finish(turn["id"], reply="Fixed it.")
    assert (await desk.run(run_id)).status == "succeeded"


async def test_a_call_the_same_agent_repeats_after_a_short_break_is_a_new_one(desk: Desk) -> None:
    """Its process never ended, so it knows what it did: a second email is meant."""
    await desk.bot(security_level="autonomous")
    _, turn, _ = await working(desk, SESSION)
    await desk.post(turn["id"], "tool-calls", SEND)
    await cron(desk, later=GOES_QUIET)

    await desk.post(turn["id"], "tool-calls", {**SEND, "callId": "c2"})

    assert len(outbox(desk)) == 2


async def test_the_time_a_computer_was_away_doesnt_count(desk: Desk) -> None:
    _, turn, run_id = await working(desk, SESSION)
    async with desk.db() as db:  # ten minutes of work, then three hours of nothing
        now = datetime.now(UTC)
        quiet = {"started_at": now - 3 * HOUR - 10 * MINUTE, "last_event_at": now - 3 * HOUR}
        await db.execute(update(LocalTurn).values(**quiet))
        await db.commit()
    await cron(desk)

    await desk.send_events(turn["id"])

    worked = (await desk.turn(run_id)).worked_seconds
    assert 9 * 60 < worked < 11 * 60
    await cron(desk)
    assert (await desk.turn(run_id)).state == "working"


async def test_stopping_a_turn_that_went_quiet_tells_its_desktop_when_it_is_back(desk: Desk) -> None:
    _, turn, run_id = await working(desk, SESSION)
    await cron(desk, later=GOES_QUIET)

    await desk.client.post(f"{desk.org}/runs/{run_id}/cancel")

    assert (await desk.send_events(turn["id"])).json() == {"stop": True}
    assert (await desk.send_events(turn["id"])).status_code == 409
    assert (await desk.take(running=[])).status_code == 204


async def test_after_a_day_of_silence_it_fails(desk: Desk) -> None:
    _, _, run_id = await working(desk, SESSION)
    await cron(desk, later=GOES_QUIET)

    await cron(desk, later=25 * HOUR)

    assert (await desk.run(run_id)).error == "Lost contact with Ali's PC."


async def test_the_backup_takes_over_from_a_quiet_desktop_unless_something_was_changed(desk: Desk) -> None:
    await desk.bot(backup_model_id=BACKUP)
    _, _, run_id = await working(desk, SESSION, READ)
    await cron(desk, later=GOES_QUIET)
    assert (await desk.turn(run_id)).state == "interrupted"
    await cron(desk, later=8 * MINUTE)
    assert (await desk.run(run_id)).status == "succeeded"

    _, turn, changed = await working(desk, SESSION, EDIT)
    await cron(desk, later=GOES_QUIET)
    await cron(desk, later=8 * MINUTE)
    assert (await desk.turn(changed)).state == "interrupted"
    assert (await desk.send_events(turn["id"])).json() == {"stop": False}


async def test_a_backup_that_takes_over_from_a_quiet_desktop_knows_what_may_have_been_read(desk: Desk) -> None:
    await desk.bot(backup_model_id=BACKUP)
    _, _, run_id = await working(desk, SESSION)
    await cron(desk, later=GOES_QUIET)

    await cron(desk, later=8 * MINUTE)

    run = await desk.run(run_id)
    assert (run.status, run.has_read) == ("succeeded", True)


async def test_what_is_approved_while_the_computer_is_quiet_is_done_then_and_once(desk: Desk) -> None:
    thread, turn, _ = await working(desk, SESSION)
    await desk.post(turn["id"], "tool-calls", SEND)
    await cron(desk, later=GOES_QUIET)

    await answer(desk)

    assert len(outbox(desk)) == 1
    shown = await view(desk, thread)
    assert (shown["state"], shown["waitingReason"]) == ("interrupted", "lost")
    told = (await desk.post(turn["id"], "tool-calls", SEND)).json()  # the same agent is back, and asks again
    assert (told["status"], told["isError"], len(outbox(desk))) == ("done", False, 1)


async def test_what_was_approved_just_before_the_computer_went_quiet_is_done_too(desk: Desk) -> None:
    _, turn, run_id = await working(desk, SESSION)
    await desk.post(turn["id"], "tool-calls", SEND)
    await answer(desk)  # its agent would make it at its next ask, but there is no next ask
    await app_closed(desk, run_id, ago=20 * MINUTE)

    await cron(desk)
    await cron(desk)

    assert ((await desk.turn(run_id)).state, len(outbox(desk))) == ("interrupted", 1)
    assert ": done" in (await desk.take_turn(running=[]))["prompt"]


# Its agent is gone, at every moment


async def test_an_app_that_was_closed_goes_on_at_once_when_it_is_open_again(desk: Desk) -> None:
    running = {**EDIT, "id": "s9", "status": "running"}
    thread, turn, run_id = await working(desk, SESSION, {"type": "text", "text": "Looking. "}, running)
    await app_closed(desk, run_id)

    again = await desk.take_turn(running=[])

    assert (again["id"], again["continues"], again["resumeSessionId"]) == (turn["id"], True, "session-1")
    assert "Look at what you already did" in again["prompt"]
    [step] = await calls(desk, run_id)
    assert (step.status, step.error) == ("failed", "Cut off before it finished.")
    assert (await desk.turn(run_id)).has_read  # its last steps may never have reached us
    assert (await desk.take(running=[turn["id"]])).status_code == 204
    await desk.finish(turn["id"], reply="Fixed it.")
    waited = [part for part in (await desk.messages(thread))[-1]["parts"] if part["type"] == "waited"]
    assert waited[0]["waits"][0]["reason"] == "lost" and 50 <= waited[0]["seconds"] <= 90


async def test_a_turn_whose_answer_got_lost_on_the_way_is_handed_out_again_as_new(desk: Desk) -> None:
    """The app never got it, so no agent was started: there is nothing to go on with."""
    _, turn, run_id = await working(desk)

    again = await desk.take_turn(running=[])

    assert (again["id"], again["prompt"], again["continues"]) == (turn["id"], turn["prompt"], False)
    taken = await desk.turn(run_id)
    assert (taken.attempts, taken.cut_offs) == (1, 0)


async def test_without_a_session_a_turn_that_was_cut_off_is_not_started_again(desk: Desk) -> None:
    """All we heard is that it read, but what we didn't hear may be more."""
    _, _, run_id = await working(desk, READ)
    await app_closed(desk, run_id)

    async with jobs_held(desk.app.state.runs):
        assert (await desk.take(running=[])).status_code == 204
    await desk.idle()

    failed = await desk.run(run_id)
    assert failed.status == "failed" and failed.error is not None
    assert "was cut off and can't pick up where it left off" in failed.error


async def test_cut_off_before_a_person_answered_it_waits_for_the_answer_without_an_agent(desk: Desk) -> None:
    thread, turn, run_id = await working(desk, SESSION)
    await desk.post(turn["id"], "tool-calls", SEND)
    await app_closed(desk, run_id)

    assert (await desk.take(running=[])).status_code == 204
    shown = await view(desk, thread)
    assert (shown["state"], shown["waitingReason"]) == ("parked", "approval")
    await answer(desk)

    prompt = (await desk.take_turn(running=[]))["prompt"]
    assert "demo.send_email" in prompt and ": done" in prompt
    await desk.post(turn["id"], "tool-calls", {**SEND, "callId": "c2"})
    assert len(outbox(desk)) == 1


async def test_cut_off_after_the_yes_and_before_the_call_the_call_is_made_once(desk: Desk) -> None:
    _, turn, run_id = await working(desk, SESSION)
    await desk.post(turn["id"], "tool-calls", SEND)
    await answer(desk)  # the app would make it at its next ask, but there is no next ask
    assert outbox(desk) == []
    await app_closed(desk, run_id)

    assert (await desk.take(running=[])).status_code == 204
    await desk.idle()

    assert len(outbox(desk)) == 1
    assert ": done" in (await desk.take_turn(running=[]))["prompt"]


async def test_cut_off_during_a_call_it_waits_until_the_call_is_over(desk: Desk) -> None:
    await desk.bot(security_level="autonomous")
    _, turn, run_id = await working(desk, SESSION)
    await desk.post(turn["id"], "tool-calls", SEND)

    async def as_if(**values: Any) -> None:
        async with desk.db() as db:
            await db.execute(update(ToolExecution).values(**values))
            await db.commit()

    await as_if(status="started", result=None, finished_at=None, started_at=datetime.now(UTC))
    await app_closed(desk, run_id)
    assert (await desk.take(running=[])).status_code == 204
    assert (await desk.turn(run_id)).state == "working"

    await as_if(started_at=datetime.now(UTC) - 16 * MINUTE)  # whoever made it died
    prompt = (await desk.take_turn(running=[]))["prompt"]

    assert "It isn't known whether this was done." in prompt
    assert len(outbox(desk)) == 1


async def test_a_yes_the_agent_heard_before_it_was_cut_off_doesnt_count_twice(desk: Desk) -> None:
    _, turn, run_id = await working(desk, SESSION)
    await desk.post(turn["id"], "permissions", RUN_TESTS)
    await answer(desk)
    assert (await desk.post(turn["id"], "permissions", RUN_TESTS)).json()["decision"] == "allow"
    await app_closed(desk, run_id)
    await desk.take_turn(running=[])

    again = await desk.post(turn["id"], "permissions", {**RUN_TESTS, "requestId": "r2"})

    assert again.json()["decision"] == "pending"


async def test_a_yes_that_comes_just_after_the_app_was_closed_is_kept_for_it(desk: Desk) -> None:
    """The app's question is still being waited for here when the app is killed: nobody hears that answer."""
    _, turn, run_id = await working(desk, SESSION)
    await desk.post(turn["id"], "permissions", RUN_TESTS)
    killed = asyncio.Event()

    async def until_killed(scope: Any, receive: Any, send: Any) -> None:
        read = False

        async def next_message() -> Any:
            nonlocal read
            if read:
                await killed.wait()
                return {"type": "http.disconnect"}
            message = await receive()
            read = not message.get("more_body")
            return message

        await desk.app(scope, next_message, send)

    transport = httpx.ASGITransport(app=until_killed)
    async with httpx.AsyncClient(transport=transport, base_url=desk.client.base_url) as app:
        url, headers = f"{DESKTOP}/turns/{turn['id']}/permissions", bearer(desk.token)
        asking = asyncio.create_task(app.post(url, json=RUN_TESTS, params={"wait": 10}, headers=headers))
        await asyncio.sleep(0.2)
        killed.set()
        await answer(desk)
        await asking
    await app_closed(desk, run_id)
    await desk.take_turn(running=[])

    again = await desk.post(turn["id"], "permissions", {**RUN_TESTS, "requestId": "r2"})
    once_more = await desk.post(turn["id"], "permissions", {**RUN_TESTS, "requestId": "r3"})

    assert again.json()["decision"] == "allow"
    assert once_more.json()["decision"] == "pending"  # it counts once


async def test_an_agent_that_is_cut_off_again_and_again_is_given_up(desk: Desk) -> None:
    _, _, run_id = await working(desk, SESSION)
    async with desk.db() as db:
        await db.execute(update(LocalTurn).values(cut_offs=8))
        await db.commit()
    await app_closed(desk, run_id)

    async with jobs_held(desk.app.state.runs):
        await desk.take(running=[])
    await desk.idle()

    assert (await desk.run(run_id)).error == "Claude Code on Ali's PC was cut off 9 times before it could finish."


# Two desktops, and the app from before


async def test_another_desktop_never_gets_a_turn_that_was_begun_elsewhere(desk: Desk) -> None:
    _, turn, run_id = await working(desk, SESSION)
    _, laptop = await ready_desktop(desk.client, "Ali's laptop")
    await app_closed(desk, run_id)

    assert (await desk.take(laptop, running=[])).status_code == 204
    await cron(desk)
    assert (await desk.take(laptop, running=[])).status_code == 204

    assert (await desk.take_turn(running=[]))["id"] == turn["id"]


@pytest.mark.parametrize("events", [[], [READ]])
async def test_the_app_from_before_loses_a_quiet_turn_as_it_did(desk: Desk, events: list[dict[str, Any]]) -> None:
    run_id = await desk.send(await desk.dm(), "Fix the failing test")
    turn = await desk.take_turn()
    await desk.send_events(turn["id"], *events)

    assert (await desk.take()).status_code == 204  # never the same turn twice
    await cron(desk, later=GOES_QUIET)

    failed = await desk.run(run_id)
    assert (failed.status, failed.error) == ("failed", "Lost contact with Ali's PC.")
    assert (await desk.send_events(turn["id"])).status_code == 409


async def test_the_app_from_before_never_gets_a_turn_that_was_begun(desk: Desk) -> None:
    _, _, run_id = await working(desk, SESSION, EDIT)
    async with desk.db() as db:
        await db.execute(update(LocalTurn).where(LocalTurn.run_id == run_id).values(state="queued"))
        await db.commit()

    assert (await desk.take()).status_code == 204


async def test_what_the_app_says_it_runs_may_be_nonsense(desk: Desk) -> None:
    _, turn, _ = await working(desk, SESSION)

    assert (await desk.take(running=["x", str(uuid.uuid4()), turn["id"]])).status_code == 204
