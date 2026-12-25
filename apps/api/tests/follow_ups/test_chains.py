"""Coming back more than once (ADR 0054): a chain of follow-ups ends, the last one says so, and a check that found
nothing new leaves no message behind."""

import uuid
from datetime import datetime, timedelta
from typing import Any

from langchain_core.language_models import BaseChatModel
from sqlalchemy import select, update

from src.models import FollowUp, RunEvent, Thread
from src.services.follow_up_service import MAX_TIMES, MAX_TIMES_AFTER_READING, MAX_TIMES_UNTIL
from tests.follow_ups.world import START, World, follow_up

EMAIL: tuple[str, dict[str, Any]] = (
    "demo__send_email",
    {"to": "sara@acme.dev", "subject": "Hi", "body": "Any news?"},
)


async def test_without_an_end_it_comes_back_a_few_times_and_the_last_one_says_so(world: World) -> None:
    world.plan(follow_up(in_days=1))
    await world.ask()
    for time in range(1, MAX_TIMES + 1):
        model = world.plan(follow_up(in_days=1))
        await world.later(days=1)
        note = str(model.prompts[0][-1].content)
        if time < MAX_TIMES:
            left = MAX_TIMES - time
            assert f"You may set {left} more for this" in note
        else:
            assert "This is the last time you come back for this by yourself" in note
            assert "This was the last time you could come back" in world.answers(model)
    await world.later(days=1)
    assert len(await world.all_runs()) == 1 + MAX_TIMES
    assert {one.status for one in await world.follow_ups()} == {"came_back"}


async def test_a_new_request_from_a_person_starts_counting_again(world: World) -> None:
    world.plan(follow_up(in_days=1))
    await world.ask()
    for _ in range(MAX_TIMES):
        world.plan(follow_up(in_days=1))
        await world.later(days=1)
    world.plan(follow_up(in_days=1))
    await world.ask("Keep going please")
    assert (await world.follow_ups())[-1].status == "waiting"


async def test_until_a_date_it_goes_on_to_the_end_and_not_past_it(world: World) -> None:
    await world.in_zone("Europe/Berlin")
    world.plan(follow_up(in_days=1, until="2027-03-10"))
    await world.ask("Check the price every day until the 10th")
    model = world.plan(follow_up(in_days=1))  # it needn't say the end again
    for _ in range(MAX_TIMES + 2):
        await world.later(days=1)
    assert "until Wednesday 10 March 2027, 23:59 in Europe/Berlin" in str(model.prompts[0][-1].content)
    assert (await world.only_waiting()).due_at == START + timedelta(days=MAX_TIMES + 3)

    model = world.plan(follow_up(in_days=5))
    await world.later(days=1)
    assert "That's after the end of this: Wednesday 10 March 2027" in world.answers(model)
    assert [one.status for one in await world.follow_ups() if one.status == "waiting"] == []


async def test_it_cant_move_the_end_a_person_gave(world: World) -> None:
    world.plan(follow_up(in_days=1, until="2027-03-05"))
    await world.ask()
    world.plan(follow_up(in_days=1, until="2027-04-05"))
    await world.later(days=1)
    first, second = await world.follow_ups()
    assert first.until is not None and second.until == first.until
    world.plan(follow_up(in_days=1, until="2027-03-04"))
    await world.later(days=1)
    assert (await world.follow_ups())[-1].until == first.until - timedelta(days=1)  # sooner is fine


async def test_nor_give_itself_one_later(world: World) -> None:
    world.plan(follow_up(in_days=1))
    await world.ask()
    world.plan(follow_up(in_days=1, until="2027-04-05"))
    await world.later(days=1)
    assert (await world.follow_ups())[-1].until is None


async def test_even_with_an_end_there_is_a_most(world: World) -> None:
    world.plan(follow_up(in_minutes=5, until="2027-04-05"))
    await world.ask()
    async with world.runs.sessionmaker() as db:
        await db.execute(update(FollowUp).values(times=MAX_TIMES_UNTIL - 1))
        await db.commit()
    model = world.plan(follow_up(in_minutes=5))
    await world.later(minutes=5)
    assert "This is the last time you come back for this by yourself" in str(model.prompts[0][-1].content)
    assert "This was the last time you could come back" in world.answers(model)


async def test_an_end_that_may_come_from_an_email_allows_fewer(world: World) -> None:
    world.plan(("demo__read_inbox", {}), follow_up(in_days=1, until="2027-05-20"))
    await world.ask("Summarise my inbox")
    world.plan(follow_up(in_days=1))
    await world.later(days=1)
    assert [one.most_times for one in await world.follow_ups()] == [MAX_TIMES_AFTER_READING] * 2

    async with world.runs.sessionmaker() as db:
        await db.execute(update(FollowUp).where(FollowUp.status == "waiting").values(times=MAX_TIMES_AFTER_READING - 2))
        await db.commit()
    model = world.plan(follow_up(in_days=1))
    await world.later(days=1)
    assert "This is the last time you come back for this by yourself" in str(model.prompts[0][-1].content)


async def test_what_it_reads_later_doesnt_shorten_what_a_person_asked_for(world: World) -> None:
    await _quiet(world)
    world.plan(("demo__read_inbox", {}), follow_up(in_days=1))
    await world.later(days=1)
    assert [(one.tainted, one.most_times) for one in await world.follow_ups()] == [
        (False, MAX_TIMES_UNTIL),
        (True, MAX_TIMES_UNTIL),
    ]


# Nothing new


async def _quiet(world: World) -> None:
    world.plan(follow_up(in_days=1, until="2027-03-30"))
    await world.ask("Tell me when the price drops")


async def test_a_check_that_found_nothing_new_leaves_one_line_and_no_message(world: World) -> None:
    await _quiet(world)
    before = [message.id for message in await world.messages()]
    async with world.runs.sessionmaker() as db:
        at = await db.scalar(select(Thread.last_message_at))
    for _ in range(3):
        model = world.plan(("demo__current_time", {}), follow_up(in_days=1, nothing_new=True))
        await world.later(days=1)
        assert len(model.prompts) == 2  # it isn't asked for an answer nobody needs

    assert [message.id for message in await world.messages()] == before
    one = await world.only()
    assert (one.status, one.times, one.quiet_times) == ("waiting", 3, 3)
    assert one.due_at == world.now + timedelta(days=1)
    async with world.runs.sessionmaker() as db:
        assert await db.scalar(select(Thread.last_message_at)) == at  # the chat didn't move up
        quiet = list(await db.scalars(select(RunEvent).where(RunEvent.kind == "run_quiet")))
        assert len(quiet) == 3 and all(event.payload["messageId"] for event in quiet)
    assert all(run.quiet and run.status == "succeeded" for run in (await world.all_runs())[1:])

    away = (await world.client.get(f"{world.org}/away")).json()
    assert not any(item["source"] == "follow-up" for item in away["done"])

    world.plan()  # the price dropped: now it says something
    await world.later(days=1)
    assert [message.text for message in (await world.messages())[-2:]] == [
        "Follow-up: Check whether Sara replied",
        "Done.",
    ]


async def test_it_cant_be_quiet_when_somebody_asked_or_when_it_did_something(world: World) -> None:
    model = world.plan(follow_up(in_days=1, nothing_new=True))
    await world.ask()
    assert "nothing_new is only for a check you came back for by yourself" in world.answers(model)
    assert await world.follow_ups() == []

    await _quiet(world)
    model = world.plan(EMAIL, follow_up(in_days=1, nothing_new=True), follow_up(in_days=1))
    await world.later(days=1)
    assert "You did something here that people should know about" in world.answers(model)
    assert (await world.messages())[-1].text == "Done."
    assert [one.status for one in await world.follow_ups()] == ["came_back", "waiting"]


async def test_somebody_who_writes_while_it_looks_gets_an_answer(world: World) -> None:
    await _quiet(world)
    model = world.plan(("demo__current_time", {}), follow_up(in_days=1, nothing_new=True))
    asked = False

    async def model_for(_org: uuid.UUID, _model: str, _requester: uuid.UUID | None = None) -> BaseChatModel:
        nonlocal asked
        if not asked:
            asked = True
            urgent = {"text": "URGENT: what is the price right now?", "deliverNow": True}
            sent = await world.client.post(f"{world.thread}/messages", json=urgent)
            assert sent.status_code == 201, sent.text
        return model

    world.runs.model_for = model_for
    await world.later(days=1)
    assert "URGENT" in str(model.prompts[-1])
    assert "nothing_new is only for a check you came back for by yourself" in world.answers(model)
    assert (await world.messages())[-1].text == "Done."


async def test_the_last_check_always_says_something(world: World) -> None:
    world.plan(follow_up(in_days=1, until="2027-03-02 09:03"))
    await world.ask()
    model = world.plan(follow_up(in_days=1, nothing_new=True))
    await world.later(days=1)
    assert "This was the last time you could come back" in world.answers(model)
    assert (await world.messages())[-1].text == "Done."


async def test_what_a_quiet_check_read_taints_the_next_one(world: World) -> None:
    await _quiet(world)
    world.plan(("demo__read_inbox", {}), follow_up(in_days=1, nothing_new=True))
    await world.later(days=1)
    one = await world.only()
    assert (one.status, one.tainted, one.quiet_times) == ("waiting", True, 1)
    assert isinstance(one.due_at, datetime)
