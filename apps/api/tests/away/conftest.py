"""A small team with records to report on: Ali (owner) and Sara (member) in Acme, one bot, and each
person's own chat with it. Runs, tool calls and the rest are written straight into the database, as
the worker leaves them."""

import hashlib
import uuid
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.database import utcnow
from src.models import Approval, Membership, Message, Run, ThreadParticipant, ToolExecution
from tests.account.test_members import _invite, _sign_in
from tests.conftest import TEST_SETTINGS, FakeEmailSender, FakeProviders, api_client, sign_up

HOUR = timedelta(hours=1)


@dataclass
class Team:
    app: FastAPI
    client: httpx.AsyncClient  # Ali is signed in
    org_id: uuid.UUID
    ali: uuid.UUID
    sara: uuid.UUID
    bot: uuid.UUID
    alis_chat: uuid.UUID
    saras_chat: uuid.UUID

    @property
    def url(self) -> str:
        return f"/api/v1/orgs/{self.org_id}/away"

    @property
    def db(self) -> async_sessionmaker[AsyncSession]:
        maker: async_sessionmaker[AsyncSession] = self.app.state.runs.sessionmaker
        return maker

    async def sign_in(self, email: str) -> None:
        await _sign_in(self.client, email)

    async def report(self) -> dict[str, Any]:
        response = await self.client.get(self.url)
        assert response.status_code == 200, response.text
        found: dict[str, Any] = response.json()
        return found

    async def seen(self, report: dict[str, Any], *, done: bool = False) -> None:
        response = await self.client.post(f"{self.url}/seen", json={"until": report["until"], "done": done})
        assert response.status_code == 204, response.text

    async def add(self, *rows: Any) -> None:
        async with self.db() as db:
            for row in rows:  # one at a time: some point at the one before
                db.add(row)
                await db.flush()
            await db.commit()

    async def run(
        self,
        asked: str | None = "Tidy my inbox",
        *,
        tools: Sequence[tuple[str, str, str]] = (),  # (tool, risk, status)
        ago: timedelta = HOUR,
        status: str = "succeeded",
        by: uuid.UUID | None = None,
        chat: uuid.UUID | None = None,
        parts: list[dict[str, Any]] | None = None,
        author: str = "user",
        **extra: Any,
    ) -> uuid.UUID:
        """A run that ended `ago`, in Ali's chat unless said otherwise."""
        by = by or self.ali
        chat = chat or (self.alis_chat if by == self.ali else self.saras_chat)
        ended = utcnow() - ago
        run = Run(
            id=uuid.uuid4(),
            org_id=self.org_id,
            bot_id=extra.pop("bot_id", self.bot),
            thread_id=chat,
            requester_id=by,
            status=status,
            max_steps=10,
            max_seconds=60,
            created_at=ended - timedelta(minutes=2),
            finished_at=ended if status in ("succeeded", "failed", "cancelled") else None,
            **extra,
        )
        rows: list[Any] = []
        if asked is not None or parts is not None:
            message = Message(
                id=uuid.uuid4(),
                org_id=self.org_id,
                thread_id=chat,
                author_type=author,
                author_id=by if author == "user" else None,
                parts=parts if parts is not None else [{"type": "text", "text": asked}],
            )
            run.trigger_message_id = message.id
            rows.append(message)
        rows.append(run)
        for at, (tool, risk, tool_status) in enumerate(tools):
            rows.append(self.call(run.id, tool, risk, tool_status, at=ended + timedelta(milliseconds=at)))
        await self.add(*rows)
        return run.id

    def call(
        self, run_id: uuid.UUID, tool: str, risk: str, status: str, *, at: datetime, **extra: Any
    ) -> ToolExecution:
        return ToolExecution(
            id=uuid.uuid4(),
            org_id=self.org_id,
            run_id=run_id,
            tool_call_id=uuid.uuid4().hex,
            tool_name=tool,
            status=status,
            risk=risk,
            args={},
            args_hash=extra.pop("args_hash", hashlib.sha256(b"{}").hexdigest()),
            created_at=at,
            **extra,
        )

    async def approval(
        self, run_id: uuid.UUID, chat: uuid.UUID, tool: str = "demo.send_email", **extra: Any
    ) -> uuid.UUID:
        """A call of that run waiting for a person."""
        call = self.call(run_id, tool, "external-send", "waiting_approval", at=utcnow())
        approval = Approval(
            id=uuid.uuid4(),
            org_id=self.org_id,
            run_id=run_id,
            thread_id=chat,
            bot_id=self.bot,
            tool_execution_id=call.id,
            tool_name=tool,
            risk="external-send",
            title="Send an email",
            summary="Send an email to sara@acme.dev: Launch",
            reason="risk=external-send → ask",
            args={"to": "sara@acme.dev", "subject": "Launch"},
            expires_at=utcnow() + timedelta(hours=20),
            **extra,
        )
        await self.add(call, approval)
        return approval.id

    async def member(self, user_id: uuid.UUID, **values: Any) -> None:
        """Set what the membership remembers (when they were last here, their email)."""
        async with self.db() as db:
            await db.execute(
                update(Membership)
                .where(Membership.org_id == self.org_id, Membership.user_id == user_id)
                .values(**values)
            )
            await db.commit()

    async def read_chat(self, user_id: uuid.UUID, chat: uuid.UUID, at: datetime) -> None:
        async with self.db() as db:
            await db.execute(
                update(ThreadParticipant)
                .where(ThreadParticipant.thread_id == chat, ThreadParticipant.participant_id == user_id)
                .values(last_read_at=at)
            )
            await db.commit()


async def make_team(app: FastAPI, client: httpx.AsyncClient) -> Team:
    ali = await sign_up(client, name="Ali", email="ali@acme.dev")
    org_id = ali["organizations"][0]["id"]
    org = f"/api/v1/orgs/{org_id}"
    bot = (await client.post(f"{org}/bots", json={"name": "Scout"})).json()["id"]
    alis_chat = (await client.post(f"{org}/threads/dm", json={"botId": bot})).json()["id"]
    token = await _invite(client, org_id, "sara@acme.dev")
    client.cookies.clear()
    sara = await sign_up(client, name="Sara", email="sara@acme.dev")
    accepted = await client.post("/api/v1/invitations/accept", json={"token": token})
    assert accepted.status_code == 200, accepted.text
    saras_chat = (await client.post(f"{org}/threads/dm", json={"botId": bot})).json()["id"]
    await _sign_in(client, "ali@acme.dev")
    team = Team(
        app=app,
        client=client,
        org_id=uuid.UUID(org_id),
        ali=uuid.UUID(ali["user"]["id"]),
        sara=uuid.UUID(sara["user"]["id"]),
        bot=uuid.UUID(bot),
        alis_chat=uuid.UUID(alis_chat),
        saras_chat=uuid.UUID(saras_chat),
    )
    long_ago = utcnow() - timedelta(days=30)
    for user, chat in ((team.ali, team.alis_chat), (team.sara, team.saras_chat)):
        await team.member(user, created_at=long_ago)
        await team.read_chat(user, chat, long_ago)
    return team


@pytest.fixture
async def team(outbox: FakeEmailSender, providers: FakeProviders) -> AsyncIterator[Team]:
    async with api_client(TEST_SETTINGS, providers, outbox) as (app, client):
        team = await make_team(app, client)
        outbox.sent.clear()  # Sara's invitation
        yield team
