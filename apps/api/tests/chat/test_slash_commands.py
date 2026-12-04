"""Slash commands: a message that starts with a known `/name` (GLOSSARY). The API owns the list, so
every app shows the same menu; a task command reaches the bot as a clear instruction, through the
same run as any message (approvals, taint and limits as usual)."""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass

import httpx
import pytest
from fastapi import FastAPI

from src.services import run_service
from tests.conftest import TEST_SETTINGS, FakeProviders, api_client, sign_up


@dataclass
class Chat:
    app: FastAPI
    client: httpx.AsyncClient
    org: str
    thread: str

    async def send(self, text: str) -> httpx.Response:
        return await self.client.post(f"{self.thread}/messages", json={"text": text})

    async def bot_reads(self, run_id: str) -> str:
        """The last line of the run's history: its trigger, as the model reads it."""
        async with self.app.state.sessionmaker() as db:
            context = await run_service.run_context(db, uuid.UUID(run_id))
            await db.commit()
        return context.history[-1].text


@pytest.fixture
async def dm(providers: FakeProviders) -> AsyncIterator[Chat]:
    async with api_client(TEST_SETTINGS, providers) as (app, client):
        me = await sign_up(client)
        org = f"/api/v1/orgs/{me['organizations'][0]['id']}"
        bot = (await client.post(f"{org}/bots", json={"name": "Scout"})).json()
        thread = (await client.post(f"{org}/threads/dm", json={"botId": bot["id"]})).json()
        yield Chat(app, client, org, f"{org}/threads/{thread['id']}")


async def test_every_app_gets_the_same_list_of_slash_commands(dm: Chat) -> None:
    listed = await dm.client.get(f"{dm.org}/slash-commands")

    assert listed.status_code == 200
    by_name = {command["name"]: command for command in listed.json()}
    assert {"help", "stop", "summarize"} <= set(by_name)
    assert by_name["help"]["kind"] == "app"  # done by the app itself, never sent
    assert by_name["stop"]["kind"] == "app"
    assert by_name["summarize"]["kind"] == "task"  # the bot does it
    assert by_name["summarize"]["title"] and by_name["summarize"]["description"]
    assert "argsHint" in by_name["summarize"]


async def test_a_task_command_reaches_the_bot_as_an_instruction(dm: Chat) -> None:
    sent = await dm.send("/summarize focus on the dates")

    assert sent.status_code == 201, sent.text
    parts = sent.json()["parts"]
    assert parts[0] == {"type": "text", "text": "/summarize focus on the dates"}  # people see what they typed
    assert parts[1] == {"type": "slash-command", "name": "summarize", "args": "focus on the dates"}
    reads = await dm.bot_reads(sent.json()["runIds"][0])
    assert "/summarize" in reads and "decided" in reads and "next steps" in reads
    assert "focus on the dates" in reads


async def test_a_command_without_words_still_works(dm: Chat) -> None:
    sent = await dm.send("/summarize")

    assert sent.status_code == 201, sent.text
    assert sent.json()["parts"][1] == {"type": "slash-command", "name": "summarize", "args": ""}
    assert "/summarize" in await dm.bot_reads(sent.json()["runIds"][0])


async def test_names_are_matched_whatever_their_capitals(dm: Chat) -> None:
    sent = await dm.send("/Summarize")

    assert sent.json()["parts"][1]["name"] == "summarize"


async def test_an_app_command_is_never_sent_as_a_message(dm: Chat) -> None:
    sent = await dm.send("/stop")

    assert sent.status_code == 400
    assert "/stop" in sent.json()["detail"]


@pytest.mark.parametrize(
    "text", ["/etc/hosts is broken", "/summarized it", "a /summarize in the middle", "//summarize"]
)
async def test_text_that_isnt_a_known_command_is_an_ordinary_message(dm: Chat, text: str) -> None:
    sent = await dm.send(text)

    assert sent.status_code == 201, sent.text
    assert sent.json()["parts"] == [{"type": "text", "text": text}]
    assert await dm.bot_reads(sent.json()["runIds"][0]) == text


# /new: a fresh start. Nothing is deleted; later runs read only what follows it.


async def history(chat: Chat, run_id: str) -> list[str]:
    async with chat.app.state.sessionmaker() as db:
        context = await run_service.run_context(db, uuid.UUID(run_id))
        await db.commit()
    return [line.text for line in context.history]


@pytest.fixture(params=["dm", "group"])
async def any_chat(request: pytest.FixtureRequest, providers: FakeProviders) -> AsyncIterator[Chat]:
    """A DM with Scout, or a group with Scout and Chief."""
    async with api_client(TEST_SETTINGS, providers) as (app, client):
        me = await sign_up(client)
        org = f"/api/v1/orgs/{me['organizations'][0]['id']}"
        scout = (await client.post(f"{org}/bots", json={"name": "Scout"})).json()
        if request.param == "dm":
            thread = (await client.post(f"{org}/threads/dm", json={"botId": scout["id"]})).json()
        else:
            chief = (await client.post(f"{org}/bots", json={"name": "Chief"})).json()
            body = {"title": "Launch", "botIds": [scout["id"], chief["id"]]}
            thread = (await client.post(f"{org}/threads/groups", json=body)).json()
        yield Chat(app, client, org, f"{org}/threads/{thread['id']}")


async def test_new_is_saved_and_no_bot_replies(any_chat: Chat) -> None:
    chat = any_chat
    for delivery in ("queue", "now"):  # never a "send now" message for a working run either
        sent = await chat.client.post(f"{chat.thread}/messages", json={"text": "/new", "delivery": delivery})

        assert sent.status_code == 201, sent.text
        assert sent.json()["parts"] == [
            {"type": "text", "text": "/new"},
            {"type": "slash-command", "name": "new", "args": ""},
        ]
        assert sent.json()["runIds"] == []


async def test_new_takes_no_words(dm: Chat) -> None:
    sent = await dm.send("/new let's talk about the launch")

    assert sent.status_code == 400
    assert "/new" in sent.json()["detail"]


async def test_after_new_bots_read_only_the_messages_that_follow(any_chat: Chat) -> None:
    chat = any_chat
    before = await chat.send("The launch is on Friday")
    await chat.send("/new")
    after = await chat.send("What day is the launch?")

    assert await history(chat, after.json()["runIds"][0]) == ["What day is the launch?"]
    # A run queued before /new still answers the chat as it was when it was sent.
    assert await history(chat, before.json()["runIds"][0]) == ["The launch is on Friday"]


async def test_only_the_latest_new_counts(dm: Chat) -> None:
    await dm.send("one")
    await dm.send("/new")
    await dm.send("two")
    await dm.send("/new")
    after = await dm.send("three")

    assert await history(dm, after.json()["runIds"][0]) == ["three"]
