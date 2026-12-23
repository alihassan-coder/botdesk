"""Which of a member's computers takes a turn (ADR 0052): the one this chat's agent worked on last, while it's
online, since its session and files are there; else an always-on one that's online, then any other that is; else
the one seen last, which the turn waits for."""

import uuid
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import update

from src.core.database import utcnow
from src.models import Bot, Desktop
from src.models.desktop import LocalAgentModel
from src.services import desktop_service
from src.services.desktop_service import ReadyAgent
from tests.local_agents.conftest import Desk
from tests.local_agents.desktops import agent, bearer, ready_desktop, report
from tests.local_agents.test_link_codes import LINK, LINK_CODE, MINI_PC

CLAUDE_CODE = LocalAgentModel("claude-code", "default")


class Computers:
    """Ali's laptop (the desktop app, from `desk`) and his mini PC (the command), and which of them is online."""

    def __init__(self, desk: Desk) -> None:
        self.desk = desk
        self.tokens = {desk.desktop["id"]: desk.token}

    async def add_mini_pc(self, **tool: Any) -> str:
        code = (await self.desk.client.post(LINK_CODE)).json()["code"]
        linked = (await self.desk.client.post(LINK, json={**MINI_PC, "code": code})).json()
        await report(self.desk.client, linked["token"], {**agent(), **tool})
        self.tokens[linked["desktop"]["id"]] = linked["token"]
        return str(linked["desktop"]["id"])

    async def add_laptop(self, name: str) -> str:
        desktop, token = await ready_desktop(self.desk.client, name)
        self.tokens[desktop["id"]] = token
        return str(desktop["id"])

    async def seen(self, minutes_ago: dict[str, float]) -> None:
        """When each was seen last. Online is within a minute and a half."""
        async with self.desk.db() as db:
            for desktop_id, minutes in minutes_ago.items():
                query = update(Desktop).where(Desktop.id == uuid.UUID(desktop_id))
                await db.execute(query.values(last_seen_at=utcnow() - timedelta(minutes=minutes)))
            await db.commit()

    async def handed_to(self, run_id: uuid.UUID) -> str:
        return str((await self.desk.turn(run_id)).desktop_id)

    async def answer(self, desktop_id: str) -> None:
        """The computer takes its turn and answers."""
        client, headers = self.desk.client, bearer(self.tokens[desktop_id])
        taken = await client.get("/api/v1/desktop/turns/next", params={"running": ""}, headers=headers)
        assert taken.status_code == 200, taken.text
        body = {"status": "succeeded", "reply": "Done.", "sessionId": f"session-{desktop_id[:8]}"}
        finished = await client.post(f"/api/v1/desktop/turns/{taken.json()['id']}/finish", json=body, headers=headers)
        assert finished.status_code == 204, finished.text
        await self.desk.idle()


@pytest.fixture
def computers(desk: Desk) -> Computers:
    return Computers(desk)


async def test_a_new_chat_goes_to_the_always_on_computer(desk: Desk, computers: Computers) -> None:
    mini = await computers.add_mini_pc()
    laptop = desk.desktop["id"]
    await computers.seen({mini: 1, laptop: 0})  # both online; the laptop called in later

    assert await computers.handed_to(await desk.send(await desk.dm(), "Fix the failing test")) == mini


async def test_a_chat_stays_on_the_computer_its_agent_worked_on_last(desk: Desk, computers: Computers) -> None:
    laptop, dm = desk.desktop["id"], await desk.dm()
    await desk.send(dm, "Fix the failing test")
    await computers.answer(laptop)
    mini = await computers.add_mini_pc()

    again = await desk.send(dm, "And the linter")

    assert await computers.handed_to(again) == laptop
    assert (await desk.turn(again)).resume_session_id == f"session-{laptop[:8]}"
    await computers.answer(laptop)

    # The laptop is closed: the mini PC takes over, and keeps the chat when the laptop is back.
    await computers.seen({laptop: 5})
    third = await desk.send(dm, "Now the docs")
    assert await computers.handed_to(third) == mini
    await computers.answer(mini)
    await computers.seen({laptop: 0, mini: 1})
    assert await computers.handed_to(await desk.send(dm, "And the changelog")) == mini


async def test_a_turn_nobody_took_doesnt_hold_the_chat(desk: Desk, computers: Computers) -> None:
    laptop, dm = desk.desktop["id"], await desk.dm()
    waiting = await desk.send(dm, "Fix the failing test")
    assert await computers.handed_to(waiting) == laptop
    assert (await desk.client.post(f"{desk.org}/runs/{waiting}/cancel")).status_code < 300
    await desk.idle()
    mini = await computers.add_mini_pc()

    assert await computers.handed_to(await desk.send(dm, "Never mind, run the linter")) == mini


async def test_with_none_online_it_waits_for_the_one_seen_last(desk: Desk, computers: Computers) -> None:
    laptop, dm = desk.desktop["id"], await desk.dm()
    mini = await computers.add_mini_pc()
    await computers.seen({mini: 60, laptop: 10})

    assert await computers.handed_to(await desk.send(dm, "Fix the failing test")) == laptop


async def test_among_other_computers_that_are_online_its_always_the_same_one(desk: Desk, computers: Computers) -> None:
    """Each calls in every few seconds: the one seen last changes all the time."""
    laptop = desk.desktop["id"]
    newer = await computers.add_laptop("Ali's laptop")
    for later, earlier in ((laptop, newer), (newer, laptop)):
        await computers.seen({later: 0, earlier: 1})
        async with desk.db() as db:
            chosen = await desktop_service.ready_desktop(db, await _ali(desk), CLAUDE_CODE)
        assert chosen and str(chosen.id) == newer


async def test_a_model_only_one_computer_has_goes_there(desk: Desk, computers: Computers) -> None:
    """OpenCode's models are those of the keys set up on each computer."""
    laptop, dm = desk.desktop["id"], await desk.dm()
    big = agent("opencode", name="OpenCode", models=[("anthropic/big", "Big")])
    await report(desk.client, desk.token, big)
    mini = await computers.add_mini_pc(id="opencode", name="OpenCode", models=[{"id": "opencode/free", "name": "Free"}])
    await desk.bot(model_id="desktop:opencode/default")
    await desk.send(dm, "Fix the failing test")
    await computers.answer(mini)  # so the chat ran there last

    await desk.bot(model_id="desktop:opencode/anthropic/big")
    assert await computers.handed_to(await desk.send(dm, "And the linter, with the big one")) == laptop


async def test_a_turn_nobody_took_moves_when_its_computer_goes_off(desk: Desk, computers: Computers) -> None:
    laptop, dm = desk.desktop["id"], await desk.dm()
    await desk.send(dm, "Fix the failing test")
    await computers.answer(laptop)
    mini = await computers.add_mini_pc()
    await computers.seen({laptop: 1})  # its lid was closed a moment ago
    waiting = await desk.send(dm, "Now the docs")
    assert await computers.handed_to(waiting) == laptop
    assert (await desk.take(computers.tokens[mini], running=[])).status_code == 204

    await computers.seen({laptop: 2})
    taken = (await desk.take(computers.tokens[mini], running=[])).json()

    assert taken["runId"] == str(waiting)
    assert taken["resumeSessionId"] is None  # the session is on the laptop, so it gets the whole chat
    assert "Fix the failing test" in taken["prompt"] and "Now the docs" in taken["prompt"]
    await computers.seen({mini: 2, laptop: 0})
    assert (await desk.take(running=[])).status_code == 204  # begun: it stays where its files are


async def test_what_waits_for_a_computer_that_is_off_holds_up_nothing_here(desk: Desk, computers: Computers) -> None:
    """The laptop is closed, with turns only it can do."""
    laptop = desk.desktop["id"]
    await report(desk.client, desk.token, agent("opencode", name="OpenCode", models=[("anthropic/big", "Big")]))
    free = {"id": "opencode/free", "name": "Free"}
    mini = await computers.add_mini_pc(id="opencode", name="OpenCode", models=[free])

    async def ask(name: str, model: str) -> uuid.UUID:
        bot_id = await desk.sales(f"desktop:opencode/{model}")
        async with desk.db() as db:
            await db.execute(update(Bot).where(Bot.id == uuid.UUID(bot_id)).values(name=name, handle=name))
            await db.commit()
        thread = (await desk.client.post(f"{desk.org}/threads/dm", json={"botId": bot_id})).json()
        return await desk.send(f"{desk.org}/threads/{thread['id']}", "Fix the failing test")

    for number in range(5):
        assert await computers.handed_to(await ask(f"big{number}", "anthropic/big")) == laptop
    await computers.seen({laptop: 30, mini: 0})
    own = await ask("small", "opencode/free")

    taken = await desk.take(computers.tokens[mini], running=[])
    assert taken.status_code == 200 and taken.json()["runId"] == str(own)


async def test_a_computer_without_the_tool_never_takes_the_turn(desk: Desk, computers: Computers) -> None:
    await computers.add_mini_pc(status="signed_out")
    run_id = await desk.send(await desk.dm(), "Fix the failing test")
    assert await computers.handed_to(run_id) == desk.desktop["id"]


async def _ali(desk: Desk) -> uuid.UUID:
    return uuid.UUID((await desk.client.get("/api/v1/auth/me")).json()["user"]["id"])


async def test_the_default_model_knows_where_the_turn_would_go(desk: Desk, computers: Computers) -> None:
    """A plan starts by itself, an API key doesn't: that depends on the computer the turn goes to."""
    laptop, dm = desk.desktop["id"], await desk.dm()
    await desk.send(dm, "Fix the failing test")
    await computers.answer(laptop)
    mini = await computers.add_mini_pc(usesApiKey=True)
    in_this_chat = desktop_service.BotInChat(uuid.UUID(dm.rpartition("/")[2]), uuid.UUID(desk.bot_id))
    claude = LocalAgentModel("claude-code", "default")

    async def ready(chat: desktop_service.BotInChat | None = None) -> tuple[str, list[ReadyAgent]]:
        async with desk.db() as db:
            ali = await _ali(desk)
            desktop = await desktop_service.ready_desktop(db, ali, CLAUDE_CODE, chat)
            return str(desktop.id if desktop else None), await desktop_service.ready_agents(db, ali, chat)

    assert await ready() == (mini, [ReadyAgent(claude, on_a_plan=False)])
    assert await ready(in_this_chat) == (laptop, [ReadyAgent(claude, on_a_plan=True)])


async def test_the_best_computers_tool_is_the_default(desk: Desk, computers: Computers) -> None:
    mini = await computers.add_mini_pc(id="codex", name="Codex")
    async with desk.db() as db:
        ready = await desktop_service.ready_agents(db, await _ali(desk))
    assert [r.model.agent for r in ready] == ["codex", "claude-code"]  # the mini PC is always on

    await computers.seen({mini: 5})
    async with desk.db() as db:
        ready = await desktop_service.ready_agents(db, await _ali(desk))
    assert [r.model.agent for r in ready] == ["claude-code", "codex"]
