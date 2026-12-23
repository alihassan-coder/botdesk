"""A team whose bot @coder works through Claude Code on the requester's own computer (ADR 0033), with runs
that really run (SQLite, in-memory checkpoints). Ali's desktop is linked with Claude Code ready; his
desktop app is driven by hand through the desktop routes."""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from langchain_core.language_models import BaseChatModel
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.models import Bot, LocalTurn, Run, RunEvent, UsageRecord
from src.runtime.chat_model import ModelPrice
from tests.account.test_member_keys import _team
from tests.account.test_members import _sign_in
from tests.conftest import TEST_SETTINGS, FakeProviders, api_client
from tests.local_agents.desktops import DESKTOP, bearer, ready_desktop
from tests.support.models import PlannedModel

CODER_MODEL = "desktop:claude-code/sonnet"
BACKUP = "openai:gpt-backup"


@dataclass
class Desk:
    app: FastAPI
    client: httpx.AsyncClient
    org: str  # "/api/v1/orgs/<id>"
    bot_id: str
    token: str  # Ali's desktop token
    desktop: dict[str, Any]
    backup: PlannedModel  # what any other model answers with
    real_models: Any = None  # the server's own model lookup (a stand-in when there's no key)

    def db(self) -> AsyncSession:
        sessionmaker: async_sessionmaker[AsyncSession] = self.app.state.sessionmaker
        return sessionmaker()

    async def idle(self) -> None:
        await self.app.state.runs.wait_until_idle()

    async def as_member(self, email: str) -> None:
        await _sign_in(self.client, email)

    async def dm(self) -> str:
        """The signed-in member's DM with @coder."""
        thread = (await self.client.post(f"{self.org}/threads/dm", json={"botId": self.bot_id})).json()
        return f"{self.org}/threads/{thread['id']}"

    async def send(self, thread: str, text: str) -> uuid.UUID:
        sent = await self.client.post(f"{thread}/messages", json={"text": text})
        assert sent.status_code == 201, sent.text
        await self.idle()
        return uuid.UUID(sent.json()["runIds"][0])

    async def bot(self, **values: Any) -> None:
        async with self.db() as db:
            await db.execute(update(Bot).where(Bot.id == uuid.UUID(self.bot_id)).values(**values))
            await db.commit()

    async def sales(self, model: str = BACKUP) -> str:
        """A teammate, @sales, at Autonomous. By default it works through the API (`backup` answers for it):
        with no model of its own it would get the desktop too."""
        body = {"name": "Sales", "role": "Outreach", "securityLevel": "autonomous"}
        created = await self.client.post(f"{self.org}/bots", json=body)
        assert created.status_code == 201, created.text
        sales_id = str(created.json()["id"])
        async with self.db() as db:
            await db.execute(update(Bot).where(Bot.id == uuid.UUID(sales_id)).values(model_id=model))
            await db.commit()
        return sales_id

    async def run(self, run_id: uuid.UUID) -> Run:
        async with self.db() as db:
            run = await db.get(Run, run_id)
            assert run is not None
            return run

    async def turn(self, run_id: uuid.UUID) -> LocalTurn:
        async with self.db() as db:
            turn = await db.scalar(select(LocalTurn).where(LocalTurn.run_id == run_id))
            assert turn is not None
            return turn

    async def turns(self) -> list[LocalTurn]:
        async with self.db() as db:
            return list(await db.scalars(select(LocalTurn).order_by(LocalTurn.created_at)))

    async def events(self, run_id: uuid.UUID, *kinds: str) -> list[tuple[str, dict[str, Any]]]:
        async with self.db() as db:
            rows = await db.scalars(select(RunEvent).where(RunEvent.run_id == run_id).order_by(RunEvent.id))
            return [(e.kind, e.payload) for e in rows if not kinds or e.kind in kinds]

    async def usage(self) -> list[UsageRecord]:
        async with self.db() as db:
            return list(await db.scalars(select(UsageRecord)))

    async def messages(self, thread: str) -> list[dict[str, Any]]:
        listed = (await self.client.get(f"{thread}/messages")).json()
        return list(listed if isinstance(listed, list) else listed["items"])

    # Ali's desktop app

    async def take(
        self, token: str | None = None, *, wait: int = 0, running: list[str] | None = None
    ) -> httpx.Response:
        """`running`: an app that can go on with a turn (ADR 0040) says which ones it still has. None: 0.2.1."""
        params: dict[str, Any] = {"wait": wait}
        if running is not None:
            params["running"] = ",".join(running)
        return await self.client.get(f"{DESKTOP}/turns/next", params=params, headers=bearer(token or self.token))

    async def take_turn(self, *, running: list[str] | None = None) -> dict[str, Any]:
        taken = await self.take(running=running)
        assert taken.status_code == 200, taken.text
        turn: dict[str, Any] = taken.json()
        return turn

    async def post(self, turn_id: str, what: str, body: dict[str, Any], **params: Any) -> httpx.Response:
        return await self.client.post(
            f"{DESKTOP}/turns/{turn_id}/{what}", json=body, params=params, headers=bearer(self.token)
        )

    async def send_events(self, turn_id: str, *events: dict[str, Any]) -> httpx.Response:
        return await self.post(turn_id, "events", {"events": list(events)})

    async def finish(self, turn_id: str, **body: Any) -> httpx.Response:
        finished = await self.post(turn_id, "finish", {"status": "succeeded", **body})
        await self.idle()
        return finished


@pytest.fixture
async def desk(providers: FakeProviders) -> AsyncIterator[Desk]:
    """Ali owns the org and Sara is a member. @coder (Ask before acting) works through Claude Code; Ali's
    PC is linked with Claude Code ready. Ali is signed in."""
    async with api_client(TEST_SETTINGS, providers) as (app, client):
        backup = PlannedModel()

        async def model_for(_org: uuid.UUID, _model_id: str, _requester: uuid.UUID | None = None) -> BaseChatModel:
            return backup

        async def price_for(_org: uuid.UUID, model_id: str, _requester: uuid.UUID | None = None) -> ModelPrice:
            return ModelPrice(model_id=model_id, provider=model_id.partition(":")[0], pricing=None)

        app.state.runs.enabled = True
        real_models = app.state.runs.model_for
        app.state.runs.model_for = model_for
        app.state.runs.price_for = price_for
        org, _, _ = await _team(client)
        await _sign_in(client, "ali@acme.dev")
        body = {
            "name": "Coder",
            "modelId": CODER_MODEL,
            "securityLevel": "ask-before-acting",
            "instructions": "You fix bugs.",
        }
        bot = (await client.post(f"{org}/bots", json=body)).json()
        desktop, token = await ready_desktop(client)
        yield Desk(app, client, org, bot["id"], token, desktop, backup, real_models)
