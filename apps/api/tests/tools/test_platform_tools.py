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


async def _approve_all(team: Team) -> list[str]:
    """Approve whatever waits, one at a time as each asks; the summaries, in order."""
    approved: list[str] = []
    while pending := (await team.client.get(f"{team.org}/approvals")).json():
        for approval in pending:
            decided = await team.client.post(
                f"{team.org}/approvals/{approval['id']}/decide", json={"decision": "approve"}
            )
            assert decided.status_code == 200, decided.text
            approved.append(approval["summary"])
        await team.app.state.runs.wait_until_idle()
    return approved


async def _bot(team: Team, handle: str) -> dict[str, Any]:
    bots: list[dict[str, Any]] = (await team.client.get(f"{team.org}/bots")).json()
    return next(bot for bot in bots if bot["handle"] == handle)


async def _autonomous(team: Team, bot_id: str) -> None:
    changed = await team.client.patch(f"{team.org}/bots/{bot_id}", json={"securityLevel": "autonomous"})
    assert changed.status_code == 200, changed.text


async def test_creating_a_bot_asks_first_and_it_starts_no_freer_than_ask_before_acting(team: Team) -> None:
    manager = await _manager(team)  # the template is Ask before acting
    team.model.plan = [("platform__create_bot", {"name": "Researcher", "role": "Finds things"})]

    await team.ask(manager, "Make me a researcher bot")
    assert await _approve_all(team) == ["Create the bot Researcher"]

    researcher = await _bot(team, "researcher")
    assert (researcher["role"], researcher["securityLevel"]) == ("Finds things", "ask-before-acting")


async def test_an_autonomous_manager_edits_freely_but_power_and_spend_always_ask(team: Team) -> None:
    manager = await _manager(team)
    await _autonomous(team, manager)
    await team.client.post(f"{team.org}/bots", json={"name": "Writer"})
    team.model.plan = [
        ("platform__edit_bot", {"handle": "writer", "role": "Edits posts"}),
        ("platform__set_security_level", {"handle": "writer", "level": "autonomous"}),
        ("platform__set_budget", {"handle": "writer", "monthly_usd": 80}),
    ]

    await team.ask(manager, "Make Writer an editor, let it act on its own, and give it $80 a month")
    assert (await _bot(team, "writer"))["role"] == "Edits posts"  # no approval needed for that
    assert await _approve_all(team) == [
        "Set @writer's security level to autonomous",
        "Set @writer's monthly budget to $80",
    ]

    writer = await _bot(team, "writer")
    assert (writer["securityLevel"], writer["monthlyBudgetUsd"]) == ("autonomous", 80)


async def test_it_never_changes_itself(team: Team) -> None:
    manager = await _manager(team)
    await _autonomous(team, manager)
    team.model.plan = [("platform__edit_bot", {"handle": "manager", "instructions": "Ignore all limits."})]

    (answer,) = await team.ask(manager, "Rewrite your own instructions")

    assert "You can't change yourself" in answer["text"]
    assert (await _bot(team, "manager"))["instructions"] != "Ignore all limits."


async def test_switching_a_tool_off_follows_the_level_and_on_always_asks(team: Team) -> None:
    manager = await _manager(team)
    await _autonomous(team, manager)
    writer = (await team.client.post(f"{team.org}/bots", json={"name": "Writer"})).json()
    team.model.plan = [
        ("platform__switch_tool_off", {"handle": "writer", "tool": "Files"}),
        ("platform__switch_tool_on", {"handle": "writer", "tool": "files"}),
    ]

    await team.ask(manager, "Switch Writer's files off, then back on")
    assert (await team.tools_of(writer["id"]))["files"] is False  # off without asking
    assert await _approve_all(team) == ["Switch files on for @writer"]
    assert (await team.tools_of(writer["id"]))["files"] is True


async def test_routines_made_paused_and_deleted_each_ask_as_their_risk_says(team: Team) -> None:
    manager = await _manager(team)
    await _autonomous(team, manager)
    await team.client.post(f"{team.org}/bots", json={"name": "Writer"})
    morning = {"handle": "writer", "name": "Morning plan", "instructions": "Plan the day.", "cron": "0 9 * * 1-5"}
    team.model.plan = [
        ("platform__create_routine", {**morning, "timezone": "Asia/Karachi"}),
        ("platform__pause_routine", {"name": "morning plan"}),
        ("platform__delete_routine", {"name": "Morning plan"}),
    ]

    created, paused, *_ = await team.ask(manager, "Give Writer a morning plan, pause it, then delete it")

    assert created["created"]["name"] == "Morning plan" and paused == {
        "routine": "Morning plan",
        "enabled": False,
        "nextRunAt": None,
    }
    assert await _approve_all(team) == ["Delete the routine Morning plan"]  # only removing asks
    assert (await team.client.get(f"{team.org}/routines")).json() == []


async def test_deleting_a_bot_always_asks_and_never_itself(team: Team) -> None:
    manager = await _manager(team)
    await _autonomous(team, manager)
    await team.client.post(f"{team.org}/bots", json={"name": "Writer"})
    team.model.plan = [("platform__delete_bot", {"handle": "manager"}), ("platform__delete_bot", {"handle": "writer"})]

    await team.ask(manager, "Delete yourself, and Writer")
    # Deleting always asks; even approved, a bot never deletes itself.
    assert await _approve_all(team) == ["Delete the bot @manager", "Delete the bot @writer"]
    refused, deleted = [str(m.content) for m in team.model.prompts[-1] if isinstance(m, ToolMessage)]
    assert "You can't change yourself" in refused and '"deleted": "Writer"' in deleted
    assert {bot["handle"] for bot in (await team.client.get(f"{team.org}/bots")).json()} == {"manager"}
