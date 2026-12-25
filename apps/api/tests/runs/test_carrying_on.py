"""A long job goes on by itself (ADR 0054 §2), in real runs on SQLite: at its limit, with its plan unfinished and
something done, a run gets as much again, a few times. It stops where somebody has to look: stuck, stopped, out of
budget, or at a limit a person set."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
from langchain_core.messages import BaseMessage
from pydantic import Field
from sqlalchemy import select, update

from src.models import Run, RunEvent
from src.runtime.limits import ROUNDS
from src.runtime.runner import RunManager
from src.services import round_service
from tests.conftest import TEST_SETTINGS, FakeProviders, api_client, sign_up
from tests.runs.test_continue_run import World
from tests.support.models import PlannedModel

STEPS = 2  # each round: two tool calls (showing its plan is free)

Call = tuple[str, dict[str, Any]]
LOOK: Call = ("demo__read_inbox", {})
UNKNOWN: Call = ("demo__no_such_tool", {})


def plan(*done: bool) -> Call:
    steps = [{"step": f"Step {i}", "status": "done" if each else "pending"} for i, each in enumerate(done, 1)]
    return "update_plan", {"steps": steps}


def note(number: int) -> Call:
    return "demo__create_note", {"title": f"Hotel {number}", "body": "Checked."}


def notes(count: int) -> list[Call]:
    return [note(number) for number in range(count)]


@asynccontextmanager
async def a_world(providers: FakeProviders, *, steps: int = STEPS, seconds: int = 60) -> AsyncIterator[World]:
    """Ali's bot Sam, whose rounds are this long."""
    settings = TEST_SETTINGS.model_copy(update={"run_max_steps": steps, "run_max_seconds": seconds})
    async with api_client(settings, providers) as (app, client):
        me = await sign_up(client)
        org = f"/api/v1/orgs/{me['organizations'][0]['id']}"
        bot = (await client.post(f"{org}/bots", json={"name": "Sam", "securityLevel": "autonomous"})).json()
        thread = (await client.post(f"{org}/threads/dm", json={"botId": bot["id"]})).json()
        app.state.runs.enabled = True
        world = World(app, client, PlannedModel(), org, f"{org}/threads/{thread['id']}")
        world.use(world.model)
        yield world


@pytest.fixture
async def world(providers: FakeProviders) -> AsyncIterator[World]:
    async with a_world(providers) as world:
        yield world


async def work(world: World, *calls: Call) -> Run:
    world.model.plan = list(calls)
    await world.send("Compare the hotels")
    return await world.newest_run()


async def rounds_shown(world: World) -> list[dict[str, Any]]:
    async with world.app.state.sessionmaker() as db:
        found = select(RunEvent.payload).where(RunEvent.kind == "run_round").order_by(RunEvent.id)
        return list(await db.scalars(found))


async def change_bot(world: World, **fields: Any) -> None:
    bot = (await world.client.get(f"{world.org}/bots")).json()[0]
    changed = await world.client.patch(f"{world.org}/bots/{bot['id']}", json=fields)
    assert changed.status_code == 200, changed.text


def stopped_for_continue(run: Run) -> bool:
    return (run.status, run.error_code) == ("succeeded", "limit")


async def test_it_goes_on_until_the_work_is_done(world: World) -> None:
    run = await work(world, plan(False, False), *notes(5))

    assert (run.status, run.error_code, run.round) == ("succeeded", None, 3)
    assert await rounds_shown(world) == [{"round": 2, "of": ROUNDS}, {"round": 3, "of": ROUNDS}]
    (reply,) = await world.bot_messages()  # one message, and nothing to press
    assert reply.text == "Done."
    assert not any(part["type"] == "limit-stop" for part in reply.parts)
    # It's told which round it is in, and that what it wrote is in the chat already.
    told = [str(message.content) for message in world.model.prompts[-1]]
    assert any("round 2 of 4" in text for text in told) and any("round 3 of 4" in text for text in told)


async def test_after_four_rounds_it_stops_and_offers_continue(world: World) -> None:
    run = await work(world, plan(False, False), *notes(20))

    assert stopped_for_continue(run) and run.round == ROUNDS
    assert [shown["round"] for shown in await rounds_shown(world)] == [2, 3, 4]
    (reply,) = await world.bot_messages()
    assert reply.parts[-1]["type"] == "limit-stop"
    # Continue gives it as much again, once: it doesn't start four rounds over.
    await world.press_continue(str(run.id))
    again = await world.newest_run()
    assert stopped_for_continue(again) and again.round == ROUNDS


async def test_continue_is_one_more_round_wherever_it_stopped(world: World) -> None:
    run = await work(world, plan(False, False), LOOK, LOOK, *notes(20))
    assert stopped_for_continue(run) and run.round == 1  # it only read
    await world.press_continue(str(run.id))
    again = await world.newest_run()
    # One more round: its calls, and the answer. Not the three it had left.
    assert stopped_for_continue(again) and again.steps_used == run.steps_used + STEPS + 1


async def test_ticking_off_its_plan_is_getting_somewhere_too(world: World) -> None:
    run = await work(world, plan(False, False, False), LOOK, plan(True, False, False), LOOK, LOOK, LOOK, LOOK)
    assert stopped_for_continue(run) and run.round == 2  # nothing got done in the second round


@pytest.mark.parametrize(
    ("calls", "why"),
    [
        ((*notes(5),), "it shows no plan"),
        ((plan(True, True), *notes(5)), "its plan is done"),
        ((plan(False, False), LOOK, LOOK, *notes(5)), "it only looked around"),
    ],
)
async def test_it_waits_for_continue_when(world: World, calls: tuple[Call, ...], why: str) -> None:
    run = await work(world, *calls)
    assert stopped_for_continue(run) and run.round == 1, why
    assert await rounds_shown(world) == []


async def test_it_stops_when_its_last_calls_kept_failing(world: World) -> None:
    run = await work(world, plan(False, False), note(1), UNKNOWN, UNKNOWN, UNKNOWN, note(2), note(3))
    assert stopped_for_continue(run) and run.round == 2


async def test_a_person_can_switch_it_off_for_a_bot(world: World) -> None:
    await change_bot(world, carriesOn=False)
    assert stopped_for_continue(await work(world, plan(False, False), *notes(5)))


@pytest.mark.parametrize("limit", [{"maxSteps": 2}, {"maxMinutes": 5}])
async def test_a_limit_a_person_set_is_the_limit(world: World, limit: dict[str, int]) -> None:
    await change_bot(world, **limit)
    run = await work(world, plan(False, False), *notes(5))
    assert stopped_for_continue(run) and run.round == 1


class StopsAt(PlannedModel):
    """Somebody presses Stop while the model writes its `at`th answer."""

    at: int
    press: Any = None

    async def _astream(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> Any:
        if len(self.prompts) + 1 == self.at:
            await self.press()
        async for chunk in super()._astream(messages, *args, **kwargs):
            yield chunk


async def test_stop_works_in_a_later_round(world: World) -> None:
    async def press() -> None:
        async with world.app.state.sessionmaker() as db:
            await db.execute(update(Run).values(stop_requested=True))
            await db.commit()

    world.use(StopsAt(at=5, press=press))  # the second call of round 2
    run = await work(world, plan(False, False), *notes(8))
    assert (run.status, run.round) == ("cancelled", 2)


async def test_a_run_that_was_stopped_gets_no_other_round(world: World) -> None:
    run = await work(world, plan(False, False), *notes(1))
    async with world.app.state.sessionmaker() as db:
        await db.execute(update(Run).values(status="running", stop_requested=True))
        runs: RunManager = world.app.state.runs
        begun = await round_service.begin(db, run.id, 2, runs.registry, plan=[], worked_for=1, settings=runs.settings)
        assert begun is None


async def test_its_time_counts_together_however_often_it_paused(world: World) -> None:
    run = await work(world, plan(False, False), *notes(1))
    registry = world.app.state.runs.registry
    open_plan = [{"step": "Step 1", "status": "pending"}]

    async def next_round(worked: int) -> int | None:
        async with world.app.state.sessionmaker() as db:
            await db.execute(update(Run).values(worked_seconds=worked))
            return await round_service.next_round(db, run.id, registry, plan=open_plan, failures=0, working_for=30)

    assert await next_round(worked=100) == 2
    assert await next_round(worked=run.max_seconds * ROUNDS - 30) is None


class SlowOnce(PlannedModel):
    """Takes far too long over its `at`th answer, the first time."""

    at: int
    slept: list[bool] = Field(default_factory=list)

    async def _astream(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> Any:
        if len(self.prompts) + 1 == self.at and not self.slept:
            self.slept.append(True)
            await asyncio.sleep(60)
        async for chunk in super()._astream(messages, *args, **kwargs):
            yield chunk


async def test_out_of_time_in_the_middle_of_a_step_it_does_that_step_again(providers: FakeProviders) -> None:
    async with a_world(providers, steps=20, seconds=5) as world:
        world.use(SlowOnce(at=3))
        run = await work(world, plan(False, False), *notes(3))
        assert (run.status, run.error, run.round) == ("succeeded", None, 2)
        assert run.worked_seconds >= 5
        (reply,) = await world.bot_messages()
        assert reply.text == "Done."
        assert sum(part["type"] == "tool-call" for part in reply.parts) == 3  # nothing twice


async def test_a_restart_between_two_rounds_loses_none(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    runs: RunManager = world.app.state.runs
    begin = RunManager._begin_round
    crashed: list[bool] = []

    async def crash_once(self: RunManager, *args: Any) -> Any:
        begun = await begin(self, *args)  # it's in the database, but the graph never heard of it
        if not crashed:
            crashed.append(True)
            raise RuntimeError("The worker went away")
        return begun

    monkeypatch.setattr(RunManager, "_begin_round", crash_once)
    run = await work(world, plan(False, False), *notes(3))
    assert run.status == "running"
    await runs.take_turn(uuid.UUID(str(run.id)))
    again = await world.newest_run()
    assert (again.status, again.error_code, again.round) == ("succeeded", None, 2)


async def test_the_chat_can_say_which_round_it_is_in(world: World) -> None:
    await work(world, plan(False, False), *notes(5))
    async with world.app.state.sessionmaker() as db:
        await db.execute(update(Run).values(status="running"))
        await db.commit()
    (run,) = (await world.client.get(f"{world.thread}/runs")).json()["runs"]
    assert (run["round"], run["rounds"]) == (3, ROUNDS)
