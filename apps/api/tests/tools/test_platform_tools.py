"""The Manager's BotDesk tools (ADR 0029), in real runs on SQLite: off for new bots, on for the Manager
template, and every call made as the person who asked, through the same rules as the web."""

import json
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import ToolMessage
from sqlalchemy import update

from src.models import Run
from tests.conftest import TEST_SETTINGS, FakeProviders, api_client, sign_up
from tests.tools.test_on_demand_tools import PlannedModel


@dataclass
class Team:
    app: FastAPI
    client: httpx.AsyncClient
    model: PlannedModel
    org: str

    async def tools_of(self, bot_id: str) -> dict[str, bool]:
        listed = (await self.client.get(f"{self.org}/bots/{bot_id}/tools")).json()
        return {plugin["pluginId"]: plugin["enabled"] for plugin in listed["plugins"]}

    async def ask(self, bot_id: str, text: str) -> list[dict[str, Any]]:
        """Message the bot; the tool answers its model read, as JSON (or text when not JSON)."""
        chat = (await self.client.post(f"{self.org}/threads/dm", json={"botId": bot_id})).json()
        sent = await self.client.post(f"{self.org}/threads/{chat['id']}/messages", json={"text": text})
        assert sent.status_code == 201, sent.text
        await self.app.state.runs.wait_until_idle()
        answers = [str(m.content) for m in self.model.prompts[-1] if isinstance(m, ToolMessage)]
        return [_json(answer) for answer in answers]


def _json(text: str) -> dict[str, Any]:
    try:
        parsed: dict[str, Any] = json.loads(text)
        return parsed
    except json.JSONDecodeError:
        return {"text": text}


@pytest.fixture
async def team() -> AsyncIterator[Team]:
    async with api_client(TEST_SETTINGS, FakeProviders()) as (app, client):
        model = PlannedModel()

        async def model_for(_org: uuid.UUID, _model: str, _requester: uuid.UUID | None = None) -> BaseChatModel:
            return model

        app.state.runs.enabled = True
        app.state.runs.model_for = model_for
        me = await sign_up(client)
        yield Team(app, client, model, f"/api/v1/orgs/{me['organizations'][0]['id']}")


async def _manager(team: Team) -> str:
    hired = await team.client.post(f"{team.org}/templates/manager/hire")
    assert hired.status_code == 201, hired.text
    bot_id: str = hired.json()["id"]
    return bot_id


async def test_a_new_bot_doesnt_get_botdesk_tools_but_the_manager_does(team: Team) -> None:
    sam = (await team.client.post(f"{team.org}/bots", json={"name": "Sam"})).json()
    assert (await team.tools_of(sam["id"])).get("platform") is False
    assert (await team.tools_of(await _manager(team)))["platform"] is True


async def test_the_manager_sees_the_team_as_the_person_who_asked(team: Team) -> None:
    await team.client.post(
        f"{team.org}/bots", json={"name": "Writer", "role": "Writes posts", "instructions": "Be brief."}
    )
    manager = await _manager(team)
    team.model.plan = [("platform__list_bots", {}), ("platform__get_bot", {"handle": "@writer"})]

    bots, writer = await team.ask(manager, "Who's on the team, and what does Writer do?")

    assert {bot["name"] for bot in bots["bots"]} == {"Writer", "Manager"}
    assert writer["role"] == "Writes posts" and writer["instructions"] == "Be brief."
    assert "Files" in writer["toolsOn"] and "BotDesk" in writer["toolsOff"]
    assert writer["routines"] == []


async def test_spend_and_waiting_approvals(team: Team) -> None:
    manager = await _manager(team)
    team.model.plan = [("platform__usage", {"days": 7}), ("platform__list_approvals", {})]

    usage, approvals = await team.ask(manager, "What did we spend, and what's waiting?")

    assert usage["days"] == 7 and usage["lastDaysUsd"] == 0
    assert {bot["name"] for bot in usage["bots"]} == {"Manager"}
    assert approvals == {"waiting": []}


async def test_an_unknown_bot_says_how_to_find_the_right_one(team: Team) -> None:
    manager = await _manager(team)
    team.model.plan = [("platform__get_bot", {"handle": "nobody"})]
    (answer,) = await team.ask(manager, "What does Nobody do?")
    assert "There's no bot called @nobody" in answer["text"] and "platform.list_bots" in answer["text"]


async def test_with_no_person_behind_the_task_they_refuse(team: Team) -> None:
    """A task nobody asked for (an automation with no one behind it) can't act for anyone."""
    manager = await _manager(team)

    async def model_for(_org: uuid.UUID, _model: str, _requester: uuid.UUID | None = None) -> BaseChatModel:
        async with team.app.state.sessionmaker() as db:
            await db.execute(update(Run).values(requester_id=None))
            await db.commit()
        return team.model

    team.app.state.runs.model_for = model_for
    team.model.plan = [("platform__list_bots", {})]
    (answer,) = await team.ask(manager, "Who's on the team?")
    assert "no person asked for this task" in answer["text"]
