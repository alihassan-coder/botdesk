"""A bot on a member's own computer works on one request of a chat at a time (ADR 0040): what's written to it
meanwhile waits, and starts when its turn there is done. Nobody else in the chat waits for it."""

import uuid

from sqlalchemy import select

from src.models import Run, Task
from src.services import run_service
from tests.local_agents.conftest import Desk
from tests.local_agents.test_local_tools import HANDOFF, call


async def _with_sales(desk: Desk) -> str:
    """A teammate that works through the API (`desk.backup` answers for it)."""
    body = {"name": "Sales", "role": "Outreach", "securityLevel": "autonomous"}
    created = await desk.client.post(f"{desk.org}/bots", json=body)
    assert created.status_code == 201, created.text
    return str(created.json()["id"])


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

    stopped = await desk.client.post(f"{desk.org}/runs/{first}/stop")
    await desk.idle()

    assert stopped.status_code in (200, 204), stopped.text
    assert (await desk.take_turn())["runId"] == str(second)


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
    sales = await _with_sales(desk)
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
