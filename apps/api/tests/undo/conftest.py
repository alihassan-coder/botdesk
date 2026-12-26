"""An app whose actions can be undone, and what bots did with it: written into the database as a run leaves it,
with the reply and its receipt."""

import asyncio
import uuid
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

import httpx
import pytest
from botdesk_plugin_sdk import ApiKeyAuth, PluginManifest, ToolContext, ToolError, ToolSpec, UndoResult
from pydantic import BaseModel
from sqlalchemy import select

from src.core.database import utcnow
from src.models import Message, Run, ToolExecution
from src.runtime.checking.receipt import Verdict, receipt
from src.runtime.checking.record import actions_of
from src.runtime.checking.sources import SourceCheck
from tests.away.conftest import Team, team
from tests.checking.test_check_step import office

__all__ = ["office", "team"]


class PutArgs(BaseModel):
    what: str


@dataclass
class Shelf:
    """An app on the web that things are put on. `says`: how it answers about one thing: a status, or
    something that happens instead of an answer."""

    says: dict[str, Any] = field(default_factory=dict)
    asked: list[tuple[str, str | None]] = field(default_factory=list)  # (what to take off, whose key)

    async def answer(self, request: httpx.Request) -> httpx.Response:
        what = request.url.path.strip("/")
        self.asked.append((what, request.headers.get("x-api-key")))
        said = self.says.get(what, 200)
        if isinstance(said, float):
            await asyncio.sleep(said)
            said = 200
        return httpx.Response(said if isinstance(said, int) else 503, text=said if isinstance(said, str) else "")

    def manifest(self) -> PluginManifest:
        async def put(args: PutArgs, _ctx: ToolContext) -> dict[str, Any]:
            return {"put": args.what}

        async def undo(args: PutArgs, _result: dict[str, Any], ctx: ToolContext) -> UndoResult:
            if args.what == "a bug":
                raise RuntimeError("secret things in a traceback")
            answer = await ctx.http.request("DELETE", f"https://shelf.example/{args.what}")
            if answer.status_code == 409:
                return UndoResult(False, f"{args.what} was moved since, so it stays.")
            if answer.status_code >= 400:
                raise ToolError(f"Shelf said: {answer.content.decode()}")
            return UndoResult(True, f"{args.what} is off the shelf again.")

        spec = ToolSpec(
            name="put",
            title="Put on the shelf",
            description="Puts a thing on the shelf.",
            args_model=PutArgs,
            risk="write-external",
            handler=put,
            undo=undo,
            changed=lambda result: [tuple(str(result["put"]).split("/"))] if result.get("put") else [],
            done=lambda args: f"{args.what} put on the shelf",
        )
        return PluginManifest(
            id="shelf",
            name="Shelf",
            version="1",
            description="A pretend shelf.",
            auth=ApiKeyAuth(header="X-Api-Key"),
            egress=("shelf.example",),
            tools=(spec,),
        )


@dataclass
class Desk:
    """Ali's (and Sara's) organization with a shelf, and what its bot put there."""

    team: Team
    shelf: Shelf

    @property
    def org(self) -> str:
        return f"/api/v1/orgs/{self.team.org_id}"

    async def connect(self, label: str = "Team shelf", owner: str = "org") -> uuid.UUID:
        """Whoever is signed in connects an account. Its key is made from its label."""
        body = {"connectorId": "shelf", "ownerKind": owner, "accountLabel": label, "apiKey": key_of(label)}
        made = await self.team.client.post(f"{self.org}/connections", json=body)
        assert made.status_code == 201, made.text
        return uuid.UUID(made.json()["id"])

    async def did(
        self,
        *whats: str,
        account: uuid.UUID | None = None,
        tool: str = "shelf.put",
        chat: uuid.UUID | None = None,
        reply: str = "Done.",
        call: dict[str, Any] | None = None,
        **run: Any,
    ) -> list[str]:
        """The bot did this for Ali and said so. The ids of what it did, oldest first."""
        run_id = await self.team.run(chat=chat, **run)
        now = utcnow() - timedelta(minutes=30)
        rows = []
        for at, what in enumerate(whats):
            row = self.team.call(
                run_id, tool, "write-external", "succeeded", at=now + timedelta(seconds=at), connection_id=account
            )
            row.args, row.result, row.finished_at = {"what": what}, {"put": what}, row.created_at
            for name, value in (call or {}).items():
                setattr(row, name, value)
            rows.append(row)
        await self.team.add(*rows)
        await self._replied(run_id, reply)
        return [str(row.id) for row in rows]

    async def _replied(self, run_id: uuid.UUID, text: str) -> None:
        async with self.team.db() as db:
            run = await db.get(Run, run_id)
            assert run is not None
            actions = await actions_of(db, run_id, self.team.app.state.runs.registry.get)
            sealed = receipt(actions, SourceCheck(), Verdict(note="Nobody looked."), bot_name="Scout")
            message = Message(
                id=uuid.uuid4(),
                org_id=run.org_id,
                thread_id=run.thread_id,
                author_type="bot",
                author_id=run.bot_id,
                parts=[{"type": "text", "text": text}, sealed],
                created_at=run.finished_at or utcnow(),
            )
            db.add(message)
            await db.flush()
            run.receipt, run.reply_message_id = sealed, message.id
            await db.commit()

    async def undo(self, *ids: str) -> httpx.Response:
        answered = await self.team.client.post(f"{self.org}/actions/undo", json={"actionIds": list(ids)})
        await self.team.app.state.runs.wait_until_idle()  # it may look for a lesson (ADR 0062) on the one connection
        return answered

    async def undone(self, *ids: str) -> dict[str, Any]:
        response = await self.undo(*ids)
        assert response.status_code == 200, response.text
        answer: dict[str, Any] = response.json()
        return answer

    async def said(self, chat: uuid.UUID | None = None) -> list[dict[str, Any]]:
        """The chat's messages since what was asked: the reply first."""
        found = await self.team.client.get(f"{self.org}/threads/{chat or self.team.alis_chat}/messages")
        return [message for message in found.json() if message["author"]["type"] != "user"]

    async def lines(self, chat: uuid.UUID | None = None) -> list[str]:
        """What the chat says about undoing."""
        said = await self.said(chat)
        return [message["parts"][0]["text"] for message in said if message["author"]["type"] == "system"]

    async def rows(self, chat: uuid.UUID | None = None) -> list[dict[str, Any]]:
        """The rows of the last receipt."""
        parts = [part for message in await self.said(chat) for part in message["parts"] if part["type"] == "receipt"]
        found: list[dict[str, Any]] = parts[-1]["rows"]
        return found

    async def call(self, action_id: str) -> ToolExecution:
        async with self.team.db() as db:
            call: ToolExecution | None = await db.scalar(
                select(ToolExecution).where(ToolExecution.id == uuid.UUID(action_id))
            )
        assert call is not None
        return call

    async def change(self, action_id: str, **values: Any) -> None:
        async with self.team.db() as db:
            call = await db.get(ToolExecution, uuid.UUID(action_id))
            for name, value in values.items():
                setattr(call, name, value)
            await db.commit()


def key_of(label: str) -> str:
    return f"test-shelf-key-not-real-{label.replace(' ', '-')}"


def states(answer: dict[str, Any]) -> list[str]:
    return [result["state"] for result in answer["results"]]


def off(shelf: Shelf) -> Sequence[str]:
    return [what for what, _ in shelf.asked]


@pytest.fixture
async def desk(team: Team) -> AsyncIterator[Desk]:
    shelf, runs = Shelf(), team.app.state.runs
    runs.registry.register(shelf.manifest())
    runs.tool_access.transport = httpx.MockTransport(shelf.answer)
    yield Desk(team, shelf)
