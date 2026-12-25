"""A bot that may set follow-ups, with real runs, a scripted model and a clock the test sets."""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from fastapi import FastAPI
from langchain_core.language_models import BaseChatModel
from sqlalchemy import select, update

from src.jobs.queue import JobEnv
from src.jobs.tasks import fire_follow_ups
from src.models import FollowUp, Message, Run, User
from src.runtime.runner import RunManager
from tests.support.models import PlannedModel

SET = "follow-ups__set"
START = datetime(2027, 3, 1, 9, 0, tzinfo=UTC)  # a Monday


def follow_up(**args: Any) -> tuple[str, dict[str, Any]]:
    """The model's call that sets one."""
    return SET, {"title": "Check whether Sara replied", "what": "Look for Sara's reply.", **args}


@dataclass
class World:
    app: FastAPI
    client: httpx.AsyncClient
    org: str
    bot: str
    thread: str
    now: datetime = START
    models: list[PlannedModel] = field(default_factory=list)

    @property
    def runs(self) -> RunManager:
        runs: RunManager = self.app.state.runs
        return runs

    async def in_zone(self, name: str) -> None:
        async with self.runs.sessionmaker() as db:
            await db.execute(update(User).values(timezone=name))
            await db.commit()

    def plan(self, *calls: tuple[str, dict[str, Any]]) -> PlannedModel:
        """What the bot does in its next runs: these tool calls, then an answer."""
        model = PlannedModel(plan=list(calls))

        async def model_for(_org: uuid.UUID, _model: str, _requester: uuid.UUID | None = None) -> BaseChatModel:
            return model

        self.runs.model_for = model_for
        self.models.append(model)
        return model

    async def ask(self, text: str = "Check in 3 days whether Sara replied") -> Run:
        response = await self.client.post(f"{self.thread}/messages", json={"text": text})
        assert response.status_code == 201, response.text
        await self.runs.wait_until_idle()
        return await self.newest_run()

    async def fire(self) -> None:
        """The every-minute job, now by the world's clock."""
        runs = self.runs
        env = JobEnv(runs=runs, queue=runs.queue, sessionmaker=runs.sessionmaker, settings=runs.settings)
        await fire_follow_ups(env, timestamp=int(self.now.timestamp()))
        await runs.wait_until_idle()

    async def later(self, **by: float) -> None:
        self.now += timedelta(**by)
        await self.fire()

    async def all_runs(self) -> list[Run]:
        async with self.runs.sessionmaker() as db:
            return list(await db.scalars(select(Run).order_by(Run.created_at)))

    async def newest_run(self) -> Run:
        return (await self.all_runs())[-1]

    async def follow_ups(self) -> list[FollowUp]:
        async with self.runs.sessionmaker() as db:
            return list(await db.scalars(select(FollowUp).order_by(FollowUp.created_at)))

    async def only(self) -> FollowUp:
        (one,) = await self.follow_ups()
        return one

    async def only_waiting(self) -> FollowUp:
        (one,) = [one for one in await self.follow_ups() if one.status == "waiting"]
        return one

    async def messages(self) -> list[Message]:
        async with self.runs.sessionmaker() as db:
            return list(await db.scalars(select(Message).order_by(Message.created_at)))

    async def listed(self, **params: str) -> list[dict[str, Any]]:
        response = await self.client.get(f"{self.org}/follow-ups", params=params)
        assert response.status_code == 200, response.text
        found: list[dict[str, Any]] = response.json()
        return found

    def answers(self, model: PlannedModel) -> str:
        """Everything the tools told this model, in its last prompt."""
        return "\n".join(str(message.content) for message in model.prompts[-1])
