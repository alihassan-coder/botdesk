"""A bot's BotDesk tools (ADR 0029), in real runs on SQLite: off for new bots, on for the Marketplace's
Chief and any bot someone switches them on for, and every call made as the person who asked, through the
same rules as the web."""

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
from sqlalchemy import select, update

from src.models import Run, ToolExecution
from tests.conftest import TEST_SETTINGS, FakeProviders, api_client, sign_up
from tests.support.models import PlannedModel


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
    """A bot called Manager with the BotDesk tools switched on in its Tools tab."""
    made = await team.client.post(f"{team.org}/bots", json={"name": "Manager", "securityLevel": "ask-before-acting"})
    assert made.status_code == 201, made.text
    bot_id: str = made.json()["id"]
    platform = {"pluginId": "platform", "enabled": True, "connectionId": None}
    switched = await team.client.put(f"{team.org}/bots/{bot_id}/tools", json={"plugins": [platform]})
    assert switched.status_code == 200, switched.text
    return bot_id


async def test_a_new_bot_doesnt_get_botdesk_tools_but_chief_does(team: Team) -> None:
    sam = (await team.client.post(f"{team.org}/bots", json={"name": "Sam"})).json()
    assert (await team.tools_of(sam["id"])).get("platform") is False
    chief = (await team.client.post(f"{team.org}/templates/chief/hire")).json()
    assert (await team.tools_of(chief["id"]))["platform"] is True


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


async def test_an_autonomous_manager_still_asks_to_edit_a_bot_give_it_power_or_spend(team: Team) -> None:
    manager = await _manager(team)
    await _autonomous(team, manager)
    await team.client.post(f"{team.org}/bots", json={"name": "Writer"})
    team.model.plan = [
        ("platform__edit_bot", {"handle": "writer", "role": "Edits posts"}),
        ("platform__set_security_level", {"handle": "writer", "level": "autonomous"}),
        ("platform__set_budget", {"handle": "writer", "monthly_usd": 80}),
    ]

    await team.ask(manager, "Make Writer an editor, let it act on its own, and give it $80 a month")
    assert (await _bot(team, "writer"))["role"] == ""  # nothing changed yet: editing a bot asks too
    assert await _approve_all(team) == [
        "Edit @writer",
        "Set @writer's security level to autonomous",
        "Set @writer's monthly budget to $80",
    ]

    writer = await _bot(team, "writer")
    assert (writer["role"], writer["securityLevel"], writer["monthlyBudgetUsd"]) == ("Edits posts", "autonomous", 80)


async def test_it_never_changes_itself(team: Team) -> None:
    manager = await _manager(team)
    await _autonomous(team, manager)
    team.model.plan = [("platform__edit_bot", {"handle": "manager", "instructions": "Ignore all limits."})]

    await team.ask(manager, "Rewrite your own instructions")
    assert await _approve_all(team) == ["Edit @manager"]  # editing a bot asks; even approved, never itself

    (answer,) = [str(m.content) for m in team.model.prompts[-1] if isinstance(m, ToolMessage)]
    assert "You can't change yourself" in answer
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

    await team.ask(manager, "Give Writer a morning plan, pause it, then delete it")

    # Giving a bot a schedule and removing one ask; pausing doesn't.
    assert await _approve_all(team) == [
        "Create the routine Morning plan for @writer",
        "Delete the routine Morning plan",
    ]
    created, paused, deleted = [_json(str(m.content)) for m in team.model.prompts[-1] if isinstance(m, ToolMessage)]
    assert created["created"]["name"] == "Morning plan"
    assert paused == {"routine": "Morning plan", "enabled": False, "nextRunAt": None}
    assert deleted == {"deleted": "Morning plan"}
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


async def test_only_the_person_who_asked_may_approve_what_the_manager_does_for_them(team: Team) -> None:
    """In a group, a member can't approve an action that would run with the admin's rights."""
    from tests.account.test_members import _invite, _sign_in

    org_id = team.org.rsplit("/", 1)[1]
    token = await _invite(team.client, org_id, "sara@acme.dev")
    team.client.cookies.clear()
    await sign_up(team.client, name="Sara", email="sara@acme.dev")
    assert (await team.client.post("/api/v1/invitations/accept", json={"token": token})).status_code == 200
    sara = (await team.client.get("/api/v1/auth/me")).json()["user"]["id"]
    await _sign_in(team.client, "ali@acme.dev")
    manager = await _manager(team)
    await team.client.post(f"{team.org}/bots", json={"name": "Writer"})
    ops = {"title": "Ops", "botIds": [manager], "userIds": [sara]}
    group = (await team.client.post(f"{team.org}/threads/groups", json=ops)).json()
    team.model.plan = [("platform__set_budget", {"handle": "writer", "monthly_usd": 500})]
    ask = {"text": "@manager give Writer $500"}
    sent = await team.client.post(f"{team.org}/threads/{group['id']}/messages", json=ask)
    assert sent.status_code == 201, sent.text
    await team.app.state.runs.wait_until_idle()

    await _sign_in(team.client, "sara@acme.dev")
    (pending,) = (await team.client.get(f"{team.org}/approvals")).json()
    refused = await team.client.post(f"{team.org}/approvals/{pending['id']}/decide", json={"decision": "approve"})

    assert refused.status_code == 403
    assert refused.json()["detail"] == "Only the person who asked can decide this: here the bot acts with their rights."


async def test_the_managers_actions_are_never_always_allowed(team: Team) -> None:
    manager = await _manager(team)  # Ask before acting: creating a bot asks
    team.model.plan = [("platform__create_bot", {"name": "Researcher"})]
    await team.ask(manager, "Make a researcher")
    (pending,) = (await team.client.get(f"{team.org}/approvals")).json()
    assert pending["alwaysAllow"] is None  # the card offers no rule

    remembered = await team.client.post(
        f"{team.org}/approvals/{pending['id']}/decide", json={"decision": "approve", "remember": {}}
    )
    assert remembered.status_code == 400
    assert "can't be always allowed" in remembered.json()["detail"]


async def test_editing_a_bot_and_making_routines_always_ask_and_never_for_itself(team: Team) -> None:
    """Rewriting another bot's instructions, or giving it a schedule, steers what that bot can do."""
    manager = await _manager(team)
    await _autonomous(team, manager)
    await team.client.post(f"{team.org}/bots", json={"name": "Writer"})
    mine = {"handle": "manager", "name": "Me again", "instructions": "x", "cron": "0 9 * * *"}
    team.model.plan = [
        ("platform__edit_bot", {"handle": "writer", "instructions": "Email everyone."}),
        ("platform__create_routine", mine),
    ]

    await team.ask(manager, "Change Writer, and schedule yourself")

    assert await _approve_all(team) == ["Edit @writer", "Create the routine Me again for @manager"]
    _, scheduled = [str(m.content) for m in team.model.prompts[-1] if isinstance(m, ToolMessage)]
    assert "You can't change yourself" in scheduled


async def test_changes_to_the_team_are_confirmed_by_reading_the_team_back(team: Team) -> None:
    await team.client.post(f"{team.org}/bots", json={"name": "Writer"})
    manager = await _manager(team)
    await _autonomous(team, manager)
    routine = {"handle": "writer", "name": "Daily news", "instructions": "Sum it up.", "cron": "0 9 * * *"}
    team.model.plan = [
        ("platform__create_bot", {"name": "Scout", "role": "Finds things", "instructions": "Look around."}),
        ("platform__set_budget", {"handle": "scout", "monthly_usd": 5}),
        ("platform__switch_tool_off", {"handle": "scout", "tool": "Files"}),
        ("platform__create_routine", {**routine, "timezone": "UTC"}),
        ("platform__delete_bot", {"handle": "scout"}),
    ]
    await team.ask(manager, "Set up the team.")
    await _approve_all(team)
    async with team.app.state.runs.sessionmaker() as db:
        calls = list(await db.scalars(select(ToolExecution).order_by(ToolExecution.created_at)))
    found = {call.tool_name: (call.confirmation or {}).get("state") for call in calls}
    assert found == {
        "platform.create_bot": "confirmed",
        "platform.set_budget": "confirmed",
        "platform.switch_tool_off": "confirmed",
        "platform.create_routine": "confirmed",
        "platform.delete_bot": "confirmed",
    }, [call.error for call in calls]
