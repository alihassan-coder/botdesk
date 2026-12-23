"""A bot on a member's own computer works on one request of a chat at a time (ADR 0040): what's written to it
meanwhile waits, and is answered together when its turn there is done. Nobody else in the chat waits for it."""

import uuid

from sqlalchemy import select

from src.models import Run, Task
from src.services import run_service
from tests.local_agents.conftest import Desk
from tests.local_agents.test_local_tools import HANDOFF, call


async def test_a_second_message_waits_for_the_turn_and_then_continues_its_session(desk: Desk) -> None:
    thread = await desk.dm()
    first = await desk.send(thread, "Fix the failing test")
    turn = await desk.take_turn()

    second = await desk.send(thread, "And run the linter")

    assert (await desk.run(second)).status == "queued"
    assert (await desk.take()).status_code == 204  # no second agent in the same folder
    async with desk.db() as db:  # and nothing keeps trying it meanwhile
        assert second not in {run_id for run_id, _ in await run_service.runs_to_pick_up(db)}

    await desk.finish(turn["id"], reply="Fixed it.", sessionId="sess-1")

    assert (await desk.run(first)).status == "succeeded"
    next_turn = await desk.take_turn()
    assert (next_turn["runId"], next_turn["resumeSessionId"]) == (str(second), "sess-1")
    assert "And run the linter" in next_turn["prompt"] and "Fix the failing test" not in next_turn["prompt"]
    await desk.finish(next_turn["id"], reply="It's clean.")
    assert (await desk.run(second)).status == "succeeded"


async def test_stopping_the_turn_starts_what_waited_behind_it(desk: Desk) -> None:
    thread = await desk.dm()
    first = await desk.send(thread, "Rewrite everything")
    await desk.take_turn()
    second = await desk.send(thread, "No, only the header")

    stopped = await desk.client.post(f"{desk.org}/runs/{first}/cancel")
    await desk.idle()

    assert stopped.status_code == 200, stopped.text
    assert (await desk.take_turn())["runId"] == str(second)


async def test_what_a_stopped_message_would_have_read_is_answered_itself(desk: Desk) -> None:
    """The newest message is stopped just as the turn ends: it can't answer the earlier one any more."""
    thread = await desk.dm()
    first = await desk.send(thread, "Fix the failing test")
    await desk.take_turn()
    second, third = await desk.send(thread, "And run the linter"), await desk.send(thread, "Quickly")
    async with desk.db() as db:
        behind = await run_service.queued_behind(db, await desk.run(first))
        assert [run.id for run in behind] == [second, third]
    await desk.client.post(f"{desk.org}/runs/{third}/cancel")

    async with desk.db() as db:
        assert await run_service.read_together(db, behind) == []
    assert (await desk.run(second)).status == "queued"


async def test_a_failed_turn_starts_what_waited_behind_it(desk: Desk) -> None:
    thread = await desk.dm()
    first = await desk.send(thread, "Fix the failing test")
    turn = await desk.take_turn()
    second = await desk.send(thread, "Did it work?")

    await desk.finish(turn["id"], status="failed", error="Claude Code crashed.")

    assert (await desk.run(first)).status == "failed"
    assert (await desk.take_turn())["runId"] == str(second)


async def test_the_bot_still_works_in_another_chat(desk: Desk) -> None:
    await desk.send(await desk.dm(), "Fix the failing test")
    group = await desk.client.post(f"{desk.org}/threads/groups", json={"title": "Launch", "botIds": [desk.bot_id]})
    elsewhere = await desk.send(f"{desk.org}/threads/{group.json()['id']}", "@coder write the release notes")

    assert (await desk.run(elsewhere)).status == "waiting_desktop"
    assert {(await desk.take_turn())["runId"] for _ in range(2)} >= {str(elsewhere)}


async def test_nobody_else_in_the_chat_waits_for_it(desk: Desk) -> None:
    """Neither another bot someone writes to, nor the teammate the turn itself waits for."""
    sales = await desk.sales()
    group = await desk.client.post(
        f"{desk.org}/threads/groups", json={"title": "Launch", "botIds": [desk.bot_id, sales]}
    )
    thread = f"{desk.org}/threads/{group.json()['id']}"
    await desk.send(thread, "@coder prepare the launch")
    turn = await desk.take_turn()
    waiting = await desk.send(thread, "@coder and the press kit")  # older than what follows

    asked = await desk.send(thread, "@sales who are our top customers?")
    await call(desk, turn["id"], "team__handoff", HANDOFF)
    await desk.idle()

    assert (await desk.run(waiting)).status == "queued"
    assert (await desk.run(asked)).status == "succeeded"
    async with desk.db() as db:
        [task] = await db.scalars(select(Task))
        child = await db.get(Run, uuid.UUID(str(task.child_run_id)))
    assert child is not None and child.status == "succeeded"


# What was written meanwhile gets one answer


async def test_messages_written_meanwhile_are_answered_together(desk: Desk) -> None:
    thread = await desk.dm()
    first = await desk.send(thread, "Fix the failing test")
    turn = await desk.take_turn()
    waited = [await desk.send(thread, text) for text in ("And run the linter", "Skip the docs", "Then push")]

    await desk.finish(turn["id"], reply="Fixed it.", sessionId="sess-1")

    assert (await desk.run(first)).status == "succeeded"
    next_turn = await desk.take_turn()
    assert next_turn["runId"] == str(waited[2])  # the newest one, so its reply comes last
    prompt = next_turn["prompt"]
    assert all(text in prompt for text in ("And run the linter", "Skip the docs", "Then push"))
    assert "answer all of them, in one reply" in prompt
    for run_id in waited[:2]:
        read = await desk.run(run_id)
        assert (read.status, read.taken_by_run_id) == ("cancelled", waited[2])
        assert [data for _, data in await desk.events(run_id, "run_finished")] == [{"status": "cancelled"}]
    assert len(await desk.events(waited[2], "message_read")) == 2
    await desk.finish(next_turn["id"], reply="Linted and pushed, without the docs.")
    assert (await desk.take()).status_code == 204  # nothing is answered twice


async def test_a_single_message_is_answered_as_always(desk: Desk) -> None:
    thread = await desk.dm()
    await desk.send(thread, "Fix the failing test")
    turn = await desk.take_turn()
    await desk.send(thread, "And run the linter")

    await desk.finish(turn["id"], reply="Fixed it.")

    assert "Answer the last message." in (await desk.take_turn())["prompt"]


async def test_what_was_written_before_a_fresh_start_keeps_its_own_answer(desk: Desk) -> None:
    thread = await desk.dm()
    await desk.send(thread, "Fix the failing test")
    turn = await desk.take_turn()
    before = await desk.send(thread, "And run the linter")
    fresh = await desk.client.post(f"{thread}/messages", json={"text": "/new"})
    assert fresh.status_code == 201, fresh.text
    after = await desk.send(thread, "What's the weather?")

    await desk.finish(turn["id"], reply="Fixed it.")

    assert (await desk.run(before)).status != "cancelled"
    assert (await desk.run(after)).status in ("queued", "waiting_desktop")


async def test_a_slash_command_keeps_its_own_answer(desk: Desk) -> None:
    thread = await desk.dm()
    await desk.send(thread, "Fix the failing test")
    turn = await desk.take_turn()
    plain = await desk.send(thread, "And run the linter")
    command = await desk.send(thread, "/summarize the open questions")

    await desk.finish(turn["id"], reply="Fixed it.")

    assert [(await desk.run(run_id)).taken_by_run_id for run_id in (plain, command)] == [None, None]
    assert "And run the linter" in (await desk.take_turn())["prompt"]
