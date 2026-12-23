"""A local turn works on its requester's computer, on their plan and in their name: when they leave the chat (or the
organization), it stops, and the chat says why. A stop that was missed does nothing more for them either."""

import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
from sqlalchemy import delete, select, update

from src.models import Approval, Run, ThreadParticipant
from src.runtime.policy import READ_TRACE
from tests.local_agents.conftest import BACKUP, Desk
from tests.local_agents.test_local_tools import outbox
from tests.local_agents.test_parking import PARKED, asked_long_ago
from tests.local_agents.waiting import EMAIL, RUN_TESTS, SEND, SESSION, app_closed, cron

ALI, SARA = "ali@acme.dev", "sara@acme.dev"
LEFT = "Whoever asked for this isn't in this chat any more, so it stopped."


@pytest.fixture
async def group(desk: Desk) -> AsyncIterator[str]:
    """Ali, Sara and @coder."""
    made = await desk.client.post(f"{desk.org}/threads/groups", json={"title": "Launch", "botIds": [desk.bot_id]})
    chat = f"{desk.org}/threads/{made.json()['id']}"
    added = await desk.client.post(f"{chat}/participants", json={"userIds": [await member(desk, SARA)], "botIds": []})
    assert added.status_code == 200, added.text
    yield chat


async def member(desk: Desk, email: str) -> str:
    members = (await desk.client.get(f"{desk.org}/members")).json()
    found: str = next(one["id"] for one in members if one["email"] == email)
    return found


async def ali_leaves(desk: Desk, group: str) -> None:
    left = await desk.client.delete(f"{group}/participants/user/{await member(desk, ALI)}")
    assert left.status_code == 200, left.text
    await desk.idle()


async def ali_is_gone(desk: Desk, group: str) -> None:
    """As if the server had died before it stopped anything: only the leaving was saved."""
    async with desk.db() as db:
        await db.execute(
            delete(ThreadParticipant).where(
                ThreadParticipant.thread_id == uuid.UUID(group.rsplit("/", 1)[-1]),
                ThreadParticipant.participant_id == uuid.UUID(await member(desk, ALI)),
            )
        )
        await db.commit()


async def works_in(desk: Desk, chat: str, *events: dict[str, Any]) -> tuple[dict[str, Any], uuid.UUID]:
    run_id = await desk.send(chat, "@coder fix the failing test")
    turn = await desk.take_turn(running=[])
    if events:
        assert (await desk.send_events(turn["id"], *events)).status_code == 200
    return turn, run_id


async def parks_in(desk: Desk, chat: str, ask: str, body: dict[str, Any]) -> tuple[dict[str, Any], uuid.UUID]:
    turn, run_id = await works_in(desk, chat, SESSION)
    await desk.post(turn["id"], ask, body)
    await asked_long_ago(desk)
    assert (await desk.send_events(turn["id"], PARKED)).status_code == 200
    await desk.idle()
    return turn, run_id


async def how(desk: Desk, run_id: uuid.UUID) -> tuple[str, str | None]:
    run = await desk.run(run_id)
    return run.status, run.error


async def approvals(desk: Desk) -> list[str]:
    async with desk.db() as db:
        return list(await db.scalars(select(Approval.status).order_by(Approval.created_at)))


async def test_leaving_a_group_stops_the_agent_at_work_and_the_others_read_why(desk: Desk, group: str) -> None:
    turn, run_id = await works_in(desk, group, SESSION)

    await ali_leaves(desk, group)

    assert (await desk.send_events(turn["id"])).json() == {"stop": True}
    assert (await desk.take(running=[])).status_code == 204
    assert (await desk.turn(run_id)).state == "cancelled"
    assert await desk.events(run_id, "run_failed") == [("run_failed", {"status": "failed", "error": LEFT})]
    await desk.as_member(SARA)
    [stopped] = (await desk.client.get(f"{group}/runs")).json()["unanswered"]
    assert (stopped["id"], stopped["status"], stopped["error"]) == (str(run_id), "failed", LEFT)


async def test_what_waited_for_them_ends_and_what_a_teammate_approves_isnt_done(desk: Desk, group: str) -> None:
    _, run_id = await parks_in(desk, group, "tool-calls", SEND)
    async with desk.db() as db:
        approval_id = await db.scalar(select(Approval.id))

    await ali_leaves(desk, group)

    await desk.as_member(SARA)
    late = await desk.client.post(f"{desk.org}/approvals/{approval_id}/decide", json={"decision": "approve"})
    await desk.idle()
    assert late.status_code == 409
    assert (await how(desk, run_id), await approvals(desk), outbox(desk)) == (("failed", LEFT), ["expired"], [])


async def test_no_backup_model_goes_on_for_them(desk: Desk, group: str) -> None:
    await desk.bot(backup_model_id=BACKUP)
    _, run_id = await works_in(desk, group, SESSION)

    await ali_leaves(desk, group)

    assert await how(desk, run_id) == ("failed", LEFT)
    assert desk.backup.prompts == []


async def test_a_teammate_leaving_stops_nothing(desk: Desk, group: str) -> None:
    turn, run_id = await works_in(desk, group, SESSION)

    left = await desk.client.delete(f"{group}/participants/user/{await member(desk, SARA)}")

    assert left.status_code == 200
    assert (await desk.send_events(turn["id"])).json() == {"stop": False}
    assert (await desk.run(run_id)).status == "waiting_desktop"


async def test_their_turns_elsewhere_go_on(desk: Desk, group: str) -> None:
    dm_turn, dm_run = await works_in(desk, await desk.dm())

    await ali_leaves(desk, group)

    assert (await desk.send_events(dm_turn["id"])).json() == {"stop": False}
    assert (await desk.run(dm_run)).status == "waiting_desktop"


# A stop that was missed


async def test_a_missed_stop_gives_their_app_nothing_and_the_minutes_look_stops_it(desk: Desk, group: str) -> None:
    turn, run_id = await works_in(desk, group, SESSION)
    await ali_is_gone(desk, group)

    called = await desk.post(turn["id"], "tool-calls", SEND)
    asked = await desk.post(turn["id"], "permissions", RUN_TESTS)
    await app_closed(desk, run_id)
    again = await desk.take(running=[])

    assert (called.status_code, asked.status_code, again.status_code) == (409, 409, 204)
    assert called.json()["detail"].startswith("You aren't in this chat any more")
    assert await approvals(desk) == []
    await cron(desk)
    assert await how(desk, run_id) == ("failed", LEFT)


async def test_a_missed_stop_makes_no_call_a_teammate_approves(desk: Desk, group: str) -> None:
    _, run_id = await parks_in(desk, group, "tool-calls", SEND)
    await ali_is_gone(desk, group)
    await desk.as_member(SARA)
    [waits] = (await desk.client.get(f"{desk.org}/approvals", params={"status": "pending"})).json()

    decided = await desk.client.post(f"{desk.org}/approvals/{waits['id']}/decide", json={"decision": "approve"})
    await desk.idle()

    assert decided.status_code == 200, decided.text
    assert (await how(desk, run_id), outbox(desk)) == (("failed", LEFT), [])


async def test_a_message_from_someone_who_left_before_its_run_began_reaches_no_computer(desk: Desk, group: str) -> None:
    runs = desk.app.state.runs
    runs.enabled = False
    run_id = await desk.send(group, "@coder fix the failing test")
    await ali_leaves(desk, group)
    runs.enabled = True
    async with desk.db() as db:
        await runs.start(db, [await desk.run(run_id)])
        await db.commit()
    await desk.idle()

    status, error = await how(desk, run_id)
    assert status == "failed" and error is not None and "isn't in this chat any more" in error
    assert await desk.turns() == []


# Leaving the organization


async def test_removed_from_the_organization_their_turns_stop_everywhere_at_once(desk: Desk, group: str) -> None:
    ali = await member(desk, ALI)
    made_owner = await desk.client.patch(f"{desk.org}/members/{await member(desk, SARA)}", json={"role": "owner"})
    assert made_owner.status_code == 200, made_owner.text
    _, in_group = await works_in(desk, group, SESSION)
    in_dm = await desk.send(await desk.dm(), "Fix the failing test")
    await desk.as_member(SARA)

    removed = await desk.client.delete(f"{desk.org}/members/{ali}")
    await desk.idle()

    assert removed.status_code == 204, removed.text
    assert [await how(desk, run_id) for run_id in (in_group, in_dm)] == [("failed", LEFT)] * 2


# What runs on the organization's models is the chat's


async def _waits_for_a_yes(desk: Desk, chat: str) -> uuid.UUID:
    await desk.bot(model_id=BACKUP)
    desk.backup.plan = [("demo__send_email", EMAIL)]
    run_id = await desk.send(chat, "@coder send the launch email")
    assert (await desk.run(run_id)).status == "waiting_approval"
    return run_id


async def test_an_approval_a_teammate_may_give_goes_on_waiting(desk: Desk, group: str) -> None:
    run_id = await _waits_for_a_yes(desk, group)

    await ali_leaves(desk, group)

    assert (await desk.run(run_id)).status == "waiting_approval"
    await desk.as_member(SARA)
    [waits] = (await desk.client.get(f"{desk.org}/approvals", params={"status": "pending"})).json()
    decided = await desk.client.post(f"{desk.org}/approvals/{waits['id']}/decide", json={"decision": "approve"})
    await desk.idle()
    assert decided.status_code == 200 and len(outbox(desk)) == 1
    assert (await desk.run(run_id)).status == "succeeded"


async def test_an_approval_only_they_could_give_doesnt_wait_for_nobody(desk: Desk, group: str) -> None:
    """What a local agent read on Ali's computer could go out with it (ADR 0042): only he may say yes."""
    run_id = await _waits_for_a_yes(desk, group)
    async with desk.db() as db:
        await db.execute(update(Approval).values(reason=f"External send · asks · {READ_TRACE}"))
        await db.execute(update(Run).values(has_read=True))
        await db.commit()

    await ali_leaves(desk, group)

    assert (await how(desk, run_id), await approvals(desk), outbox(desk)) == (("failed", LEFT), ["expired"], [])
