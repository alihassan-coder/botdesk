"""The agent's journey, end to end: everything a team does with a bot, through the public API, with
runs really running (SQLite) and no AI key, so bots answer with the built-in stand-in model, which
calls a tool when a message says `/tool <name> <args>`. Each test is one stretch of the journey; the
features are tested on their own elsewhere, these check that they work together."""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from tests.conftest import TEST_SETTINGS, FakeProviders, api_client, sign_up


@dataclass
class Team:
    """Ali's organization, with one bot (Scout) and Ali's chat with it."""

    app: FastAPI
    client: httpx.AsyncClient
    org: str
    bot: dict[str, Any]
    chat: str

    async def send(self, text: str) -> None:
        """Send a message and wait until its runs are done or paused (a paused run's reply isn't saved yet)."""
        sent = await self.client.post(f"{self.chat}/messages", json={"text": text})
        assert sent.status_code == 201, sent.text
        await self.app.state.runs.wait_until_idle()

    async def say(self, text: str) -> dict[str, Any]:
        """Send a message the bot answers straight away; its reply."""
        await self.send(text)
        return await self.last_from_bot()

    async def messages(self) -> list[dict[str, Any]]:
        listed: list[dict[str, Any]] = (await self.client.get(f"{self.chat}/messages")).json()
        return listed

    async def last_from_bot(self) -> dict[str, Any]:
        return next(m for m in reversed(await self.messages()) if m["author"]["type"] == "bot")


def text_of(message: dict[str, Any]) -> str:
    return " ".join(p["text"] for p in message["parts"] if p["type"] == "text")


@pytest.fixture
async def team() -> AsyncIterator[Team]:
    async with api_client(TEST_SETTINGS, FakeProviders()) as (app, client):
        app.state.runs.enabled = True  # runs really run; no key, so the stand-in model answers
        me = await sign_up(client)
        org = f"/api/v1/orgs/{me['organizations'][0]['id']}"
        bot = (await client.post(f"{org}/bots", json={"name": "Scout", "role": "Research"})).json()
        chat = (await client.post(f"{org}/threads/dm", json={"botId": bot["id"]})).json()
        yield Team(app, client, org, bot, f"{org}/threads/{chat['id']}")


async def test_a_person_asks_and_the_bot_answers(team: Team) -> None:
    reply = await team.say("Hello Scout, what can you do?")
    assert reply["status"] == "complete"
    assert text_of(reply)  # the stand-in says it has no model key yet


async def test_a_risky_tool_waits_for_approval_then_runs(team: Team) -> None:
    """Sending an email asks first (Ask before acting); approved, it runs and the bot reports back."""
    await team.send("/tool demo.send_email to=sara@acme.dev subject=Launch body=Hi")
    (approval,) = (await team.client.get(f"{team.org}/approvals")).json()
    assert (approval["tool"], approval["status"]) == ("demo.send_email", "pending")

    decided = await team.client.post(f"{team.org}/approvals/{approval['id']}/decide", json={"decision": "approve"})
    assert decided.status_code == 200, decided.text
    await team.app.state.runs.wait_until_idle()

    done = await team.last_from_bot()
    assert "Finished demo.send_email" in text_of(done)
    (card,) = [p for p in done["parts"] if p["type"] == "approval"]  # the reply keeps the decided card
    assert card["approvalId"] == approval["id"]
    assert (await team.client.get(f"{team.org}/approvals")).json() == []  # nothing left waiting


async def test_a_denied_tool_never_runs(team: Team) -> None:
    await team.send("/tool demo.send_email to=sara@acme.dev subject=Launch body=Hi")
    (approval,) = (await team.client.get(f"{team.org}/approvals")).json()
    await team.client.post(f"{team.org}/approvals/{approval['id']}/decide", json={"decision": "deny"})
    await team.app.state.runs.wait_until_idle()
    told = text_of(await team.last_from_bot())
    assert "A person denied this action, so it wasn't done" in told  # the bot is told; the email never went


async def test_a_bot_reads_a_skill_its_team_gave_it(team: Team) -> None:
    skill = await team.client.post(
        f"{team.org}/skills",
        json={
            "name": "weekly-report",
            "description": "How we write the weekly report.",
            "instructions": "Three bullets, then numbers.",
        },
    )
    assert skill.status_code == 201, skill.text
    switched = await team.client.put(
        f"{team.org}/bots/{team.bot['id']}/skills", json={"skillIds": [skill.json()["id"]]}
    )
    assert switched.status_code == 200

    reply = await team.say("/tool read_skill name=weekly-report")
    assert "Three bullets, then numbers." in text_of(reply)


async def test_a_bot_shows_its_plan_in_the_reply(team: Team) -> None:
    steps = (
        '{"steps": [{"step": "Read the inbox", "status": "done"}, {"step": "Draft replies", "status": "in_progress"}]}'
    )
    reply = await team.say(f"/tool update_plan {steps}")
    (plan,) = [p for p in reply["parts"] if p["type"] == "work-log"]
    assert [(i["label"], i["done"]) for i in plan["items"]] == [("Read the inbox", True), ("Draft replies", False)]


async def test_another_app_starts_a_task_with_a_webhook(team: Team) -> None:
    created = await team.client.post(
        f"{team.org}/bots/{team.bot['id']}/webhooks",
        json={"name": "New signups", "instructions": "Welcome each new user."},
    )
    assert created.status_code == 201, created.text
    url = created.json()["url"]
    before = len(await team.messages())

    posted = await team.client.post("/api/v1" + url.split("/api/v1", 1)[1], json={"email": "new@user.dev"})
    assert posted.status_code == 202
    await team.app.state.runs.wait_until_idle()

    event, answer = (await team.messages())[before:]
    assert text_of(event) == "New signups received an event"
    assert answer["author"]["type"] == "bot" and answer["status"] == "complete"


async def test_people_rate_replies_and_the_bot_keeps_count(team: Team) -> None:
    reply = await team.say("Hello")
    rated = await team.client.put(
        f"{team.chat}/messages/{reply['id']}/feedback", json={"rating": "down", "note": "Too vague"}
    )
    assert rated.status_code == 200, rated.text
    summary = (await team.client.get(f"{team.org}/bots/{team.bot['id']}/feedback")).json()
    assert (summary["up"], summary["down"]) == (0, 1)
    assert summary["notes"][0]["note"] == "Too vague"


async def test_continue_picks_up_a_task_that_hit_its_limit(team: Team) -> None:
    patched = await team.client.patch(f"{team.org}/bots/{team.bot['id']}", json={"maxSteps": 1})
    assert patched.status_code == 200, patched.text
    sent = await team.client.post(f"{team.chat}/messages", json={"text": "/tool demo.current_time"})
    (run_id,) = sent.json()["runIds"]  # one step calls the tool; the answer would need a second
    await team.app.state.runs.wait_until_idle()
    run = (await team.client.get(f"{team.org}/runs/{run_id}")).json()
    assert run["status"] == "failed"

    continued = await team.client.post(f"{team.org}/runs/{run['id']}/continue")
    assert continued.status_code == 200, continued.text
    await team.app.state.runs.wait_until_idle()
    assert (await team.client.get(f"{team.org}/runs/{run['id']}")).json()["status"] == "succeeded"
    assert "Finished demo.current_time" in text_of(await team.last_from_bot())
