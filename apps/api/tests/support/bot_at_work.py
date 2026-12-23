"""A bot in a run of its own, so a test calls its tools as a run does, through the app's own registry."""

import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from typing import Any

import httpx
from botdesk_plugin_sdk import ToolContext
from fastapi import FastAPI

from src.core.config import Settings
from tests.conftest import TEST_SETTINGS, FakeProviders, api_client, sign_up


@dataclass
class BotAtWork:
    app: FastAPI
    client: httpx.AsyncClient
    org: str
    bot: dict[str, Any]
    ctx: ToolContext
    providers: FakeProviders

    async def call(self, tool: str, *, call_id: str | None = None, **args: Any) -> dict[str, Any]:
        """The tool's result, or what its handler raised. `tool` is its full name ("files.read"). `call_id`: the
        same one again is the same call, run again after a worker stopped."""
        registered = self.app.state.runs.registry.get(tool)
        assert registered is not None
        ctx = self.as_call(call_id or f"call-{uuid.uuid4().hex}")
        result: dict[str, Any] = await registered.spec.handler(registered.spec.args_model(**args), ctx)
        return result

    def as_call(self, call_id: str) -> ToolContext:
        return replace(self.ctx, tool_call_id=call_id, idempotency_key=f"{self.ctx.run_id}:{call_id}")


@asynccontextmanager
async def a_bot_at_work(name: str, settings: Settings = TEST_SETTINGS) -> AsyncIterator[BotAtWork]:
    """A new bot with a run (a DM message starts one; runs never go further in tests)."""
    providers = FakeProviders()
    async with api_client(settings, providers) as (app, client):
        me = await sign_up(client)
        org_id = me["organizations"][0]["id"]
        org = f"/api/v1/orgs/{org_id}"
        bot = (await client.post(f"{org}/bots", json={"name": name})).json()
        thread = (await client.post(f"{org}/threads/dm", json={"botId": bot["id"]})).json()
        run_id = (await client.post(f"{org}/threads/{thread['id']}/messages", json={"text": "Hi"})).json()["runIds"][0]
        ctx = ToolContext(
            org_id=uuid.UUID(org_id),
            bot_id=uuid.UUID(bot["id"]),
            run_id=uuid.UUID(run_id),
            tool_call_id="call-1",
            idempotency_key=f"{run_id}:call-1",
            logger=logging.getLogger("test"),
        )
        yield BotAtWork(app, client, org, bot, ctx, providers)
