"""The desk an evaluation works at: the real app in-process (a throwaway in-memory database), a signed-up
person, and a fresh bot with its own chat for each case, so no case sees another's history."""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import httpx
from fastapi import FastAPI

from src.core.config import Settings
from src.main import create_app
from tests.conftest import sign_up

BOT = {
    "name": "Scout",
    "role": "Research assistant",
    "instructions": "You help the team with quick research and small tasks. Be brief.",
}


@dataclass
class Reply:
    """The bot's last message in the chat."""

    text: str
    tools: dict[str, str]  # tool name → its call's status (succeeded, failed, denied…), the last call of each
    planned: bool  # it showed a plan

    def used(self, tool: str) -> bool:
        return self.tools.get(tool) == "succeeded"


@dataclass
class Desk:
    app: FastAPI
    client: httpx.AsyncClient
    org: str
    model: str
    backup: str
    bot_id: str = ""
    chat: str = ""
    last_run: dict[str, Any] | None = None  # the run the last message started, when it was done

    async def new_bot(self, **fields: Any) -> str:
        """A fresh bot (and its chat) for the next case."""
        models = {"modelId": self.model} if self.model else {}  # none: the server's default
        body = {**BOT, **models, **({"backupModelId": self.backup} if self.backup else {}), **fields}
        created = await self.client.post(f"{self.org}/bots", json=body)
        created.raise_for_status()
        self.bot_id, self.last_run = created.json()["id"], None
        chat = (await self.client.post(f"{self.org}/threads/dm", json={"botId": self.bot_id})).json()
        self.chat = f"{self.org}/threads/{chat['id']}"
        return self.bot_id

    async def hire(self, template_id: str) -> str:
        """A bot from the Marketplace (the Manager…), and its chat, for the rest of the case."""
        hired = await self.client.post(f"{self.org}/templates/{template_id}/hire")
        hired.raise_for_status()
        self.bot_id, self.last_run = hired.json()["id"], None
        if self.model:
            changed = await self.client.patch(f"{self.org}/bots/{self.bot_id}", json={"modelId": self.model})
            changed.raise_for_status()
        chat = (await self.client.post(f"{self.org}/threads/dm", json={"botId": self.bot_id})).json()
        self.chat = f"{self.org}/threads/{chat['id']}"
        return self.bot_id

    async def bot_handles(self) -> set[str]:
        bots: list[dict[str, Any]] = (await self.client.get(f"{self.org}/bots")).json()
        return {bot["handle"] for bot in bots}

    async def send(self, text: str) -> dict[str, Any]:
        """Send a message and wait until the bot is done (or waiting for an approval). The run."""
        sent = await self.client.post(f"{self.chat}/messages", json={"text": text})
        sent.raise_for_status()
        await self.idle()
        self.last_run = await self.run(str(sent.json()["runIds"][0]))
        return self.last_run

    async def trouble(self) -> str:
        """How the last message's run ended, if not well: a run can end without a reply to read."""
        if self.last_run is None:
            return ""
        run = await self.run(str(self.last_run["id"]))
        return "" if run["status"] in ("succeeded", "waiting_approval") else f"run {run['status']}: {run.get('error')}"

    async def idle(self) -> None:
        await self.app.state.runs.wait_until_idle()

    async def run(self, run_id: str) -> dict[str, Any]:
        run: dict[str, Any] = (await self.client.get(f"{self.org}/runs/{run_id}")).json()
        return run

    async def reply(self) -> Reply:
        listed = (await self.client.get(f"{self.chat}/messages")).json()
        message: dict[str, Any] = next((m for m in reversed(listed) if m["author"]["type"] == "bot"), {"parts": []})
        parts = message.get("parts", [])
        return Reply(
            text=" ".join(p.get("text", "") for p in parts if p.get("type") == "text").strip(),
            tools={p["tool"]: p.get("status", "") for p in parts if p.get("type") == "tool-call"},
            planned=any(p.get("type") == "work-log" for p in parts),
        )

    async def approvals(self) -> list[dict[str, Any]]:
        pending: list[dict[str, Any]] = (await self.client.get(f"{self.org}/approvals")).json()
        return [a for a in pending if a.get("botId", self.bot_id) == self.bot_id]

    async def lessons(self) -> list[dict[str, Any]]:
        """What the chat's lesson cards show (ADR 0062)."""
        thread_id = self.chat.rsplit("/", 1)[1]
        listed: list[dict[str, Any]] = (
            await self.client.get(f"{self.org}/lessons", params={"threadId": thread_id})
        ).json()
        return listed

    async def teach(self, lesson: dict[str, Any]) -> None:
        """The person's "Yes, remember", for their own chats, to the card as it stands."""
        replaced = [{"id": old["id"], "text": old["text"]} for old in lesson["replaces"]["own"]]
        yes = {"answer": "remember", "text": lesson["text"], "forEveryone": False, "replaces": replaced}
        answered = await self.client.post(f"{self.org}/lessons/{lesson['id']}/answer", json=yes)
        answered.raise_for_status()

    async def decide(self, approval_id: str, decision: str, **more: Any) -> None:
        body = {"decision": decision, **more}
        answered = await self.client.post(f"{self.org}/approvals/{approval_id}/decide", json=body)
        answered.raise_for_status()
        await self.idle()

    async def deny_all(self) -> None:
        """Leave nothing waiting for the next case."""
        for approval in await self.approvals():
            await self.decide(approval["id"], "deny")


@asynccontextmanager
async def open_desk(settings: Settings, *, model: str, backup: str = "") -> AsyncIterator[Desk]:
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        app.state.runs.enabled = True
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://evals", timeout=180) as client:
            me = await sign_up(client, email=f"evals-{uuid.uuid4().hex[:8]}@example.com")
            yield Desk(app, client, f"/api/v1/orgs/{me['organizations'][0]['id']}", model, backup)
