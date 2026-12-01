"""Skills in real runs (ADR 0025), on SQLite: the system prompt lists the bot's skills, and `read_skill`
reads one (its instructions, a file of it) inside the run, with no approval and no tool record."""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass

import httpx
import pytest
from fastapi import FastAPI
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import SystemMessage, ToolMessage
from sqlalchemy import func, select

from src.models import ToolExecution
from src.runtime.skills import MAX_READ_CHARS, READ_SKILL
from tests.conftest import TEST_SETTINGS, FakeProviders, api_client, sign_up
from tests.skills.test_skills import DOWNLOAD, skills_sh
from tests.tools.test_on_demand_tools import PlannedModel

ORGS = "/api/v1/orgs"


@dataclass
class World:
    app: FastAPI
    client: httpx.AsyncClient
    model: PlannedModel
    org: str
    bot_id: str
    thread: str

    async def send(self, text: str) -> None:
        response = await self.client.post(f"{self.thread}/messages", json={"text": text})
        assert response.status_code == 201, response.text
        await self.app.state.runs.wait_until_idle()

    def system_prompt(self, call: int = 0) -> str:
        return next(m.text for m in self.model.prompts[call] if isinstance(m, SystemMessage))

    def answers(self) -> list[str]:
        """What each tool call of the run was answered, in order (from the model's last call)."""
        return [m.text for m in self.model.prompts[-1] if isinstance(m, ToolMessage)]

    async def tool_records(self) -> int:
        async with self.app.state.sessionmaker() as db:
            return int(await db.scalar(select(func.count()).select_from(ToolExecution)) or 0)


@pytest.fixture
async def world(providers: FakeProviders) -> AsyncIterator[World]:
    """Ali's bot Sam; the library has launch-posts (from skills.sh, with a reference file). Runs really run."""
    async with api_client(TEST_SETTINGS, providers) as (app, client):
        model = PlannedModel()

        async def model_for(_org: uuid.UUID, _model: str, _requester: uuid.UUID | None = None) -> BaseChatModel:
            return model

        app.state.runs.enabled = True
        app.state.runs.model_for = model_for
        me = await sign_up(client)
        org = f"{ORGS}/{me['organizations'][0]['id']}"
        providers.answer("skills.sh", handler=skills_sh())
        imported = await client.post(
            f"{org}/skills/import", json={"ref": "vercel-labs/skills/launch-posts", "hash": DOWNLOAD["hash"]}
        )
        assert imported.status_code == 201, imported.text
        bot = (await client.post(f"{org}/bots", json={"name": "Sam"})).json()
        thread = (await client.post(f"{org}/threads/dm", json={"botId": bot["id"]})).json()
        yield World(app, client, model, org, bot["id"], f"{org}/threads/{thread['id']}")


async def _give_skills(world: World) -> None:
    skills = (await world.client.get(f"{world.org}/skills")).json()
    ids = [skill["id"] for skill in skills]
    assert (
        await world.client.put(f"{world.org}/bots/{world.bot_id}/skills", json={"skillIds": ids})
    ).status_code == 200


async def test_a_bot_reads_its_skill_and_its_files(world: World) -> None:
    await _give_skills(world)
    world.model.plan = [
        (READ_SKILL, {"name": "launch-posts"}),
        (READ_SKILL, {"name": "launch-posts", "file": "references/voice.md"}),
        (READ_SKILL, {"name": "launch-posts", "file": "references/missing.md"}),
        (READ_SKILL, {"name": "cold-emails"}),
    ]
    await world.send("Write the launch post for our new release")

    prompt = world.system_prompt()
    assert "call read_skill for it first" in prompt
    assert "- launch-posts: Writes LinkedIn launch posts in our voice." in prompt
    assert world.model.offered[0][0] == READ_SKILL

    instructions, voice, missing, unknown = world.answers()
    assert instructions.startswith("# Launch posts")
    assert "name: launch-posts" not in instructions  # the frontmatter is the prompt's, not the read's
    assert "- references/voice.md" in instructions
    assert voice == "Short sentences. No hype."
    assert missing == 'The skill "launch-posts" has no file "references/missing.md".'
    assert unknown == 'You have no skill called "cold-emails". Your skills: launch-posts.'
    assert await world.tool_records() == 0  # read inside the run: nothing to approve or record


async def test_a_bot_without_skills_isnt_offered_read_skill(world: World) -> None:
    await world.send("Hello")
    assert READ_SKILL not in world.model.offered[0]
    assert "read_skill" not in world.system_prompt()


async def test_a_skill_switched_off_isnt_listed_or_read(world: World) -> None:
    await _give_skills(world)
    assert (await world.client.put(f"{world.org}/bots/{world.bot_id}/skills", json={"skillIds": []})).status_code == 200
    world.model.plan = [(READ_SKILL, {"name": "launch-posts"})]
    await world.send("Write the launch post")
    assert "launch-posts" not in world.system_prompt()
    (answer,) = world.answers()  # a tool the bot doesn't have: refused like any other
    assert "# Launch posts" not in answer


async def test_read_skill_reads_only_the_bots_own_skills(world: World) -> None:
    """Switched off between the run's start and the read: the read finds nothing."""
    from src.services import skill_service

    await _give_skills(world)
    async with world.app.state.sessionmaker() as db:
        assert await skill_service.read(db, uuid.UUID(world.bot_id), "launch-posts", None) is not None
        assert await skill_service.read(db, uuid.UUID(world.bot_id), "launch-posts", "../SKILL.md") is None
    assert (await world.client.put(f"{world.org}/bots/{world.bot_id}/skills", json={"skillIds": []})).status_code == 200
    async with world.app.state.sessionmaker() as db:
        assert await skill_service.read(db, uuid.UUID(world.bot_id), "launch-posts", None) is None


def test_a_long_file_is_read_in_part() -> None:
    from src.runtime.skills import read_text

    text = read_text("big", "notes.md", "x" * (MAX_READ_CHARS + 10), [])
    assert text.endswith("[10 more characters not shown]")
    assert len(text) < MAX_READ_CHARS + 50
