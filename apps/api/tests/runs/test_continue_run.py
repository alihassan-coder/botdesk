"""A run that reaches its limit, in real runs on SQLite: it answers with what it has and says that it
stopped there. Continue goes on from that point, with every step it took still in mind, and the rest
joins the same message."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage, ToolMessage
from sqlalchemy import select, update

from src.models import Message, Run
from src.runtime.graph.limit_stop import TOOLS_OFF
from tests.conftest import TEST_SETTINGS, FakeProviders, api_client, sign_up
from tests.support.models import PlannedModel

STEPS = 2  # each stretch of a run: two model calls


@dataclass
class World:
    app: FastAPI
    client: httpx.AsyncClient
    model: PlannedModel
    org: str
    thread: str

    async def send(self, text: str) -> None:
        response = await self.client.post(f"{self.thread}/messages", json={"text": text})
        assert response.status_code == 201, response.text
        await self.app.state.runs.wait_until_idle()

    def use(self, model: PlannedModel) -> None:
        async def model_for(_org: uuid.UUID, _model: str, _requester: uuid.UUID | None = None) -> BaseChatModel:
            return model

        self.model = model
        self.app.state.runs.model_for = model_for

    async def press_continue(self, run_id: str) -> None:
        response = await self.client.post(f"{self.org}/runs/{run_id}/continue")
        assert response.status_code == 200, response.text
        await self.app.state.runs.wait_until_idle()

    async def newest_run(self) -> Run:
        async with self.app.state.sessionmaker() as db:
            run: Run | None = (await db.scalars(select(Run).order_by(Run.created_at.desc()))).first()
        assert run is not None
        return run

    async def bot_messages(self) -> list[Message]:
        async with self.app.state.sessionmaker() as db:
            found = select(Message).where(Message.author_type == "bot").order_by(Message.created_at)
            return list(await db.scalars(found))


@pytest.fixture
async def world(providers: FakeProviders) -> AsyncIterator[World]:
    """Ali's bot Sam, whose runs get two model calls a stretch. Runs really run."""
    settings = TEST_SETTINGS.model_copy(update={"run_max_steps": STEPS})
    async with api_client(settings, providers) as (app, client):
        model = PlannedModel()

        async def model_for(_org: uuid.UUID, _model: str, _requester: uuid.UUID | None = None) -> BaseChatModel:
            return model

        app.state.runs.enabled = True
        app.state.runs.model_for = model_for
        me = await sign_up(client)
        org = f"/api/v1/orgs/{me['organizations'][0]['id']}"
        bot = (await client.post(f"{org}/bots", json={"name": "Sam", "securityLevel": "autonomous"})).json()
        thread = (await client.post(f"{org}/threads/dm", json={"botId": bot["id"]})).json()
        yield World(app, client, model, org, f"{org}/threads/{thread['id']}")


async def _stopped_run(world: World) -> str:
    """A run that needs three tool calls, so it stops at its limit of two model calls."""
    world.model.plan = [("demo__current_time", {}), ("demo__current_time", {}), ("demo__current_time", {})]
    await world.send("Check the team three times")
    run = await world.newest_run()
    assert (run.status, run.error_code) == ("succeeded", "limit"), run.error
    return str(run.id)


async def test_at_its_limit_a_run_answers_with_what_it_has_and_says_so(world: World) -> None:
    run_id = await _stopped_run(world)

    # Two working steps, then one more call that is told why, and that its tools are off.
    assert len(world.model.prompts) == STEPS + 1
    told = str(world.model.prompts[-1][-1].content)
    assert TOOLS_OFF in told and "limit of 2 model steps" in told
    # Its tools stay in the request (the provider's cache starts with them).
    assert world.model.offered[-1] == world.model.offered[0]

    (reply,) = await world.bot_messages()
    assert reply.text == "This is what I have so far."
    assert reply.parts[-1] == {
        "type": "limit-stop",
        "runId": run_id,
        "requesterId": (await world.client.get("/api/v1/auth/me")).json()["user"]["id"],
        "text": "This run reached its limit of 2 model steps.",
    }
    # The note to the model is no message in the chat.
    assert TOOLS_OFF not in str((await world.client.get(f"{world.thread}/messages")).json())


async def test_the_rest_joins_the_same_message(world: World) -> None:
    run_id = await _stopped_run(world)
    (before,) = await world.bot_messages()
    await world.press_continue(run_id)

    (reply,) = await world.bot_messages()
    assert reply.id == before.id
    assert reply.text == "This is what I have so far.\n\nDone."
    assert not any(part["type"] == "limit-stop" for part in reply.parts)
    assert sum(part["type"] == "tool-call" for part in reply.parts) == 3  # every step, before and after
    run = await world.newest_run()
    assert (run.status, run.error_code) == ("succeeded", None)


async def test_a_run_can_reach_its_limit_again_after_continue(world: World) -> None:
    world.model.plan = [("demo__current_time", {})] * 5
    await world.send("Check the team five times")
    run = await world.newest_run()
    await world.press_continue(str(run.id))
    again = await world.newest_run()
    assert (again.id, again.status, again.error_code) == (run.id, "succeeded", "limit")
    (reply,) = await world.bot_messages()
    assert sum(part["type"] == "limit-stop" for part in reply.parts) == 1

    await world.press_continue(str(run.id))
    (reply,) = await world.bot_messages()
    assert reply.text.endswith("Done.") and (await world.newest_run()).error_code is None


class NeverStops(PlannedModel):
    """Calls a tool whatever it's told, `saying` something first."""

    saying: str = ""

    def _respond(self, messages: list[BaseMessage]) -> tuple[str, dict[str, Any] | None]:
        self.prompts.append(messages)
        return self.saying, {"name": "demo__current_time", "args": {}, "id": f"call_{uuid.uuid4().hex[:12]}"}


async def test_a_call_made_at_the_limit_is_never_carried_out(world: World) -> None:
    world.use(NeverStops(saying="Let me look."))
    await world.send("Check the team")
    run = await world.newest_run()
    assert (run.status, run.error_code) == ("succeeded", "limit")
    assert len(world.model.prompts) == STEPS + 2  # asked for words once more, then no further
    (reply,) = await world.bot_messages()
    assert sum(part["type"] == "tool-call" for part in reply.parts) == STEPS


async def test_a_model_with_no_words_at_its_limit_fails_as_before_and_can_continue(world: World) -> None:
    world.use(NeverStops())
    await world.send("Check the team")
    run = await world.newest_run()
    assert (run.status, run.error_code) == ("failed", "limit")
    assert run.error == "This run reached its limit of 2 model steps."
    assert await world.bot_messages() == []

    world.use(PlannedModel())
    await world.press_continue(str(run.id))
    assert (await world.newest_run()).status == "succeeded"
    assert [message.text for message in await world.bot_messages()] == ["Done."]


async def test_continue_goes_on_from_where_the_run_stopped(world: World) -> None:
    run_id = await _stopped_run(world)
    calls_before = len(world.model.prompts)

    continued = await world.client.post(f"{world.org}/runs/{run_id}/continue")
    assert continued.status_code == 200, continued.text
    assert continued.json()["status"] == "queued"
    await world.app.state.runs.wait_until_idle()

    run = (await world.client.get(f"{world.org}/runs/{run_id}")).json()
    assert run["status"] == "succeeded", run
    # The first call after Continue already held the two tool steps from before: nothing started over.
    first_after = world.model.prompts[calls_before]
    assert sum(isinstance(m, ToolMessage) for m in first_after) == 2
    assert run["maxSteps"] - run["stepsUsed"] >= 0 and run["maxSteps"] > STEPS  # as many steps again


class Slow(PlannedModel):
    """Checks the clock, then takes longer than the run may."""

    async def _astream(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> AsyncIterator[Any]:
        if isinstance(messages[-1], ToolMessage):
            await asyncio.sleep(30)
        async for chunk in super()._astream(messages, *args, **kwargs):
            yield chunk


async def test_a_run_cut_off_by_its_time_can_continue_too(world: World) -> None:
    world.app.state.runs.settings = world.app.state.runs.settings.model_copy(update={"run_max_seconds": 1})
    world.use(Slow(plan=[("demo__current_time", {})]))
    await world.send("Check the team")
    run = await world.newest_run()
    assert (run.status, run.error_code, run.error) == (
        "failed",
        "limit",
        "This run reached its time limit of 1 seconds.",
    )

    world.use(PlannedModel(plan=[("demo__current_time", {})]))
    await world.press_continue(str(run.id))
    assert (await world.newest_run()).status == "succeeded"
    assert sum(isinstance(m, ToolMessage) for m in world.model.prompts[0]) == 1  # the step it took is still there


async def test_only_a_run_stopped_at_its_limit_continues_and_only_once(world: World) -> None:
    run_id = await _stopped_run(world)
    first = world.client.post(f"{world.org}/runs/{run_id}/continue")
    assert (await first).status_code == 200
    twice = await world.client.post(f"{world.org}/runs/{run_id}/continue")  # another tab, a moment later
    assert twice.status_code == 200  # it is going again already: nothing changes
    await world.app.state.runs.wait_until_idle()
    assert (await world.client.get(f"{world.org}/runs/{run_id}")).json()["status"] == "succeeded"

    again = await world.client.post(f"{world.org}/runs/{run_id}/continue")  # it finished this time
    assert again.status_code == 409
    assert "stopped at its limit" in again.json()["detail"]


async def test_a_chat_that_moved_on_sends_a_message_instead(world: World) -> None:
    run_id = await _stopped_run(world)
    world.model.plan = []
    await world.send("Never mind, hello")

    refused = await world.client.post(f"{world.org}/runs/{run_id}/continue")
    assert refused.status_code == 409
    assert "moved on" in refused.json()["detail"]
    assert refused.json()["code"] == "send_instead"  # the web sends a message instead


async def test_only_the_person_it_works_for_can_continue_it(world: World) -> None:
    run_id = await _stopped_run(world)
    async with world.app.state.sessionmaker() as db:  # as if someone else in this chat had asked
        await db.execute(update(Run).where(Run.id == uuid.UUID(run_id)).values(requester_id=None))
        await db.commit()
    refused = await world.client.post(f"{world.org}/runs/{run_id}/continue")
    assert refused.status_code == 403
    assert "Only the person this was done for" in refused.json()["detail"]


async def test_another_organization_cannot_continue_a_run(world: World) -> None:
    run_id = await _stopped_run(world)
    world.client.cookies.clear()
    other = await sign_up(world.client, name="Bea", email="bea@other.dev")
    other_org = f"/api/v1/orgs/{other['organizations'][0]['id']}"
    assert (await world.client.post(f"{other_org}/runs/{run_id}/continue")).status_code == 404


async def test_continue_gives_the_bots_own_steps_again(world: World) -> None:
    bot = (await world.client.get(f"{world.org}/bots")).json()[0]
    assert (await world.client.patch(f"{world.org}/bots/{bot['id']}", json={"maxSteps": 3})).status_code == 200
    world.model.plan = [("demo__current_time", {})] * 4  # one more than its three steps
    await world.send("Check the team four times")
    run = await world.newest_run()
    assert (run.max_steps, run.error_code) == (3, "limit")
    used = run.steps_used

    continued = (await world.client.post(f"{world.org}/runs/{run.id}/continue")).json()
    assert continued["maxSteps"] == used + 3
    await world.app.state.runs.wait_until_idle()
    assert (await world.client.get(f"{world.org}/runs/{run.id}")).json()["status"] == "succeeded"
