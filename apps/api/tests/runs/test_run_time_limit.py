"""A run's time limit, on SQLite where runs really run: it counts working time across every stretch
of the run (waiting for a person doesn't count), and a message taken with "send now" by a step the
limit cut short is still answered by its own run."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from langchain_core.callbacks import AsyncCallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage
from langchain_core.outputs import ChatGenerationChunk
from sqlalchemy import select

from src.models import Run
from src.runtime.runner import RunManager
from tests.conftest import TEST_SETTINGS, FakeProviders, api_client, sign_up
from tests.support.models import PlannedModel


class SlowModel(PlannedModel):
    """The planned model, taking `delays[n]` seconds to answer its n-th call (0 after the list)."""

    delays: list[float] = []

    async def _astream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[ChatGenerationChunk]:
        call = len(self.prompts)
        if call < len(self.delays):
            await asyncio.sleep(self.delays[call])
        async for chunk in super()._astream(messages, stop, run_manager, **kwargs):
            yield chunk


@dataclass
class Desk:
    app: FastAPI
    client: httpx.AsyncClient
    org: str
    chat: str

    @property
    def runs(self) -> RunManager:
        runs: RunManager = self.app.state.runs
        return runs

    def use(self, model: BaseChatModel) -> None:
        async def model_for(_org: uuid.UUID, _model: str, _requester: uuid.UUID | None = None) -> BaseChatModel:
            return model

        self.runs.model_for = model_for

    async def post(self, text: str, **extra: str) -> str:
        sent = await self.client.post(f"{self.chat}/messages", json={"text": text, **extra})
        assert sent.status_code == 201, sent.text
        run_id: str = sent.json()["runIds"][0]
        return run_id

    async def run(self, run_id: str) -> Run:
        async with self.runs.sessionmaker() as db:
            run = await db.scalar(select(Run).where(Run.id == uuid.UUID(run_id)))
        assert run is not None
        return run


@pytest.fixture
async def desk() -> AsyncIterator[Desk]:
    """Ali's DM with Sam, who asks before sending; runs may work for 2 seconds."""
    settings = TEST_SETTINGS.model_copy(update={"run_max_seconds": 2})
    async with api_client(settings, FakeProviders()) as (app, client):
        app.state.runs.enabled = True
        me = await sign_up(client)
        org = f"/api/v1/orgs/{me['organizations'][0]['id']}"
        bot = (await client.post(f"{org}/bots", json={"name": "Sam", "securityLevel": "ask-before-acting"})).json()
        chat = (await client.post(f"{org}/threads/dm", json={"botId": bot["id"]})).json()
        yield Desk(app, client, org, f"{org}/threads/{chat['id']}")


async def test_the_time_limit_counts_working_time_across_a_pause_for_approval(desk: Desk) -> None:
    # Each model call takes 1.3 s: either stretch alone fits in the 2 s limit, both together don't.
    desk.use(SlowModel(plan=[("demo__send_email", {"to": "sara@acme.dev", "subject": "Launch"})], delays=[1.3, 1.3]))
    run_id = await desk.post("Email Sara about the launch")
    await desk.runs.wait_until_idle()
    paused = await desk.run(run_id)
    assert paused.status == "waiting_approval"
    assert 1.3 <= paused.worked_seconds < 2

    await asyncio.sleep(1)  # waiting for a person doesn't use the run's time
    (pending,) = (await desk.client.get(f"{desk.org}/approvals")).json()
    decided = await desk.client.post(f"{desk.org}/approvals/{pending['id']}/decide", json={"decision": "approve"})
    assert decided.status_code == 200, decided.text
    await desk.runs.wait_until_idle()

    run = await desk.run(run_id)
    assert (run.status, run.error) == ("failed", "This run reached its time limit of 2 seconds.")
    assert run.worked_seconds >= 2


async def test_a_run_with_no_time_left_ends_as_it_resumes(desk: Desk) -> None:
    desk.use(SlowModel(plan=[("demo__send_email", {"to": "sara@acme.dev", "subject": "Launch"})]))
    run_id = await desk.post("Email Sara about the launch")
    await desk.runs.wait_until_idle()
    async with desk.runs.sessionmaker() as db:  # it used all its time before it paused
        run = await db.get(Run, uuid.UUID(run_id))
        assert run is not None and run.status == "waiting_approval"
        run.worked_seconds = 2.5
        await db.commit()

    (pending,) = (await desk.client.get(f"{desk.org}/approvals")).json()
    await desk.client.post(f"{desk.org}/approvals/{pending['id']}/decide", json={"decision": "approve"})
    await desk.runs.wait_until_idle()

    run = await desk.run(run_id)
    assert (run.status, run.error) == ("failed", "This run reached its time limit of 2 seconds.")


async def test_a_message_taken_by_a_step_the_time_limit_cut_short_is_answered_by_its_own_run(desk: Desk) -> None:
    desk.use(SlowModel(delays=[30]))  # the step that takes the message never ends in time
    desk.runs.enabled = False
    first = await desk.post("Hello")
    later = await desk.post("And this too", delivery="now")
    desk.runs.enabled = True

    await desk.runs.take_turn(uuid.UUID(first))
    await desk.runs.wait_until_idle()

    assert (await desk.run(first)).status == "failed"
    given_back = await desk.run(later)
    assert (given_back.status, given_back.taken_by_run_id) == ("succeeded", None)
