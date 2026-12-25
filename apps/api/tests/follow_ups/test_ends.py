"""What stops a follow-up (ADR 0054): its limits, the budget, and everybody it needs being gone. Each says why."""

import uuid
from datetime import timedelta

from sqlalchemy import update

from src.models import Bot, FollowUp, UsageRecord
from src.services import follow_up_service
from src.services.follow_up_service import MAX_IN_CHAT, MAX_PER_BOT
from tests.account.test_members import _invite, _sign_in
from tests.conftest import sign_up
from tests.follow_ups.world import World, follow_up


async def _one_waiting(world: World) -> FollowUp:
    world.plan(follow_up(in_days=3))
    await world.ask()
    return await world.only()


async def _nothing_comes_back(world: World, *, runs: int = 1) -> None:
    await world.later(days=3)
    assert len(await world.all_runs()) == runs


async def _in_a_group(world: World, *user_ids: str) -> None:
    body = {"title": "Launch", "botIds": [world.bot], "userIds": user_ids}
    group = await world.client.post(f"{world.org}/threads/groups", json=body)
    assert group.status_code == 201, group.text
    world.thread = f"{world.org}/threads/{group.json()['id']}"


async def test_what_is_too_soon_or_too_far_is_said_and_not_set(world: World) -> None:
    model = world.plan(follow_up(in_minutes=2), follow_up(in_days=80, until="2027-03-03"), follow_up())
    await world.ask()
    told = world.answers(model)
    assert "at least 5 minutes ahead" in told
    assert "That's after the end of this" in told
    assert "Say when in one way" in told
    assert await world.follow_ups() == []


async def test_only_so_many_wait_in_one_chat_and_for_one_bot(world: World) -> None:
    waiting = await _one_waiting(world)

    async def fill(count: int, thread_id: uuid.UUID) -> None:
        copied = {c.name: getattr(waiting, c.name) for c in FollowUp.__table__.columns}
        async with world.runs.sessionmaker() as db:
            for _ in range(count):
                own = uuid.uuid4()
                db.add(FollowUp(**{**copied, "id": own, "chain_id": own, "set_key": str(own), "thread_id": thread_id}))
            await db.commit()

    await fill(MAX_IN_CHAT - 1, waiting.thread_id)
    model = world.plan(follow_up(in_days=1))
    await world.ask("And one more")
    assert f"{MAX_IN_CHAT} follow-ups are waiting in this chat already" in world.answers(model)

    group = await world.client.post(f"{world.org}/threads/groups", json={"title": "Launch", "botIds": [world.bot]})
    assert group.status_code == 201, group.text
    await fill(MAX_PER_BOT - MAX_IN_CHAT, uuid.UUID(group.json()["id"]))
    async with world.runs.sessionmaker() as db:
        await db.execute(
            update(FollowUp).where(FollowUp.id == waiting.id).values(thread_id=uuid.UUID(group.json()["id"]))
        )
        await db.commit()
    model = world.plan(follow_up(in_days=1))
    await world.ask("And one more")
    assert f"You have {MAX_PER_BOT} follow-ups waiting already" in world.answers(model)


async def test_over_budget_it_says_so_in_the_chat_and_can_still_be_run(world: World) -> None:
    waiting = await _one_waiting(world)
    async with world.runs.sessionmaker() as db:
        await db.execute(update(Bot).values(monthly_budget_usd=1))
        db.add(
            UsageRecord(
                org_id=waiting.org_id,
                bot_id=waiting.bot_id,
                model_id="test:m",
                provider="test",
                cost_usd=5,
                created_at=world.now + timedelta(days=3),
            )
        )
        await db.commit()
    await _nothing_comes_back(world)

    missed = await world.only()
    assert missed.status == "missed" and "budget" in (missed.reason or "")
    line = (await world.messages())[-1]
    assert line.author_type == "system"
    assert line.parts[-1] == {"type": "follow-up", "followUpId": str(missed.id)}
    await world.later(minutes=1)
    assert (await world.messages())[-1].id == line.id  # said once

    async with world.runs.sessionmaker() as db:
        await db.execute(update(Bot).values(monthly_budget_usd=50))
        await db.commit()
    world.plan()
    again = await world.client.post(f"{world.org}/follow-ups/{missed.id}/run-now")
    assert again.status_code == 202, again.text
    await world.runs.wait_until_idle()
    assert (await world.only()).status == "came_back"


async def test_switching_follow_ups_off_cancels_them(world: World) -> None:
    await _one_waiting(world)
    change = {"pluginId": "follow-ups", "enabled": False, "connectionId": None}
    off = await world.client.put(f"{world.org}/bots/{world.bot}/tools", json={"plugins": [change]})
    assert off.status_code == 200, off.text
    one = await world.only()
    assert (one.status, one.reason) == ("cancelled", follow_up_service.SWITCHED_OFF)
    await _nothing_comes_back(world)


async def test_it_goes_with_its_bot(world: World) -> None:
    await _one_waiting(world)
    removed = await world.client.delete(f"{world.org}/bots/{world.bot}")
    assert removed.status_code == 204, removed.text
    assert await world.follow_ups() == []
    await _nothing_comes_back(world, runs=0)


async def test_a_run_that_was_stopped_shows_what_it_had_set(world: World) -> None:
    """It wrote no reply, so its follow-up would wait where nobody sees it."""
    world.plan(
        follow_up(in_days=3),
        ("demo__send_email", {"to": "sara@acme.dev", "subject": "Hi", "body": "Any news?"}),
    )
    async with world.runs.sessionmaker() as db:
        await db.execute(update(Bot).values(security_level="ask-before-acting"))
        await db.commit()
    run = await world.ask()
    assert run.status == "waiting_approval"
    stopped = await world.client.post(f"{world.org}/runs/{run.id}/cancel")
    assert stopped.status_code == 200, stopped.text
    one = await world.only()
    assert one.status == "waiting"
    assert (await world.messages())[-1].parts[-1] == {"type": "follow-up", "followUpId": str(one.id)}


async def test_it_ends_when_its_person_leaves_the_organization(world: World) -> None:
    """Sara asked in a group with Ali: the chat stays, she doesn't."""
    ali = (await world.client.get("/api/v1/auth/me")).json()["user"]["id"]
    org_id = world.org.rsplit("/", 1)[-1]
    token = await _invite(world.client, org_id, "sara@acme.dev")
    world.client.cookies.clear()
    sara = await sign_up(world.client, name="Sara", email="sara@acme.dev")
    assert (await world.client.post("/api/v1/invitations/accept", json={"token": token})).status_code == 200
    await _in_a_group(world, ali)
    waiting = await _one_waiting(world)
    assert str(waiting.requester_id) == sara["user"]["id"]

    await _sign_in(world.client, "ali@acme.dev")
    assert (await world.client.post(f"{world.org}/follow-ups/{waiting.id}/run-now")).status_code == 403  # not his
    left = await world.client.delete(f"{world.org}/members/{sara['user']['id']}")
    assert left.status_code == 204, left.text
    one = await world.only()
    assert (one.status, one.reason) == ("cancelled", follow_up_service.PERSON_LEFT)
    await _nothing_comes_back(world)


async def test_it_ends_when_the_bot_is_taken_out_of_the_group(world: World) -> None:
    await _in_a_group(world)
    await _one_waiting(world)
    taken = await world.client.delete(f"{world.thread}/participants/bot/{world.bot}")
    assert taken.status_code in (200, 204), taken.text
    one = await world.only()
    assert (one.status, one.reason) == ("cancelled", follow_up_service.BOT_LEFT)
    await _nothing_comes_back(world)
