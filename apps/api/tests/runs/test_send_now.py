"""Send now, for a message that waits its turn (ADR 0022): its sender can have the working bot read it
at its next step instead of after its task. Runs don't start here (the `client` fixture), so every
message's run stays queued, like one waiting behind a bot that's working."""

import uuid
from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select, update

from src.models import Run
from tests.account.test_members import _sign_in, _team
from tests.conftest import TEST_SETTINGS, FakeProviders, api_client

ORGS = "/api/v1/orgs"


@pytest.fixture
async def app_and_client() -> AsyncIterator[tuple[FastAPI, httpx.AsyncClient]]:
    async with api_client(TEST_SETTINGS, FakeProviders()) as both:
        yield both


async def _queued(client: httpx.AsyncClient, chat: str, text: str) -> str:
    sent = await client.post(f"{chat}/messages", json={"text": text})
    assert sent.status_code == 201, sent.text
    (run_id,) = sent.json()["runIds"]
    return str(run_id)


async def _deliver_now(app: FastAPI, run_id: str) -> bool:
    async with app.state.sessionmaker() as db:
        flag: bool = await db.scalar(select(Run.deliver_now).where(Run.id == uuid.UUID(run_id)))
    return flag


async def _group_with_a_bot(client: httpx.AsyncClient) -> tuple[str, str]:
    """Ali's group with Sara and the bot Sam. Returns (org path, chat path); Ali is signed in."""
    org_id, _, sara = await _team(client)
    await _sign_in(client, "ali@acme.dev")
    org = f"{ORGS}/{org_id}"
    bot = (await client.post(f"{org}/bots", json={"name": "Sam"})).json()
    group = await client.post(
        f"{org}/threads/groups", json={"title": "Launch", "botIds": [bot["id"]], "userIds": [sara]}
    )
    assert group.status_code == 201, group.text
    return org, f"{org}/threads/{group.json()['id']}"


async def _working(app: FastAPI, run_id: str) -> None:
    """The run starts (runs don't start on their own here)."""
    async with app.state.sessionmaker() as db:
        await db.execute(update(Run).where(Run.id == uuid.UUID(run_id)).values(status="running"))
        await db.commit()


async def test_the_sender_has_a_queued_message_read_now(app_and_client: tuple[FastAPI, httpx.AsyncClient]) -> None:
    app, client = app_and_client
    org, chat = await _group_with_a_bot(client)
    await _working(app, await _queued(client, chat, "@sam draft the launch post"))  # the bot's task
    waiting = await _queued(client, chat, "@sam and make it short")
    assert not await _deliver_now(app, waiting)

    response = await client.post(f"{org}/runs/{waiting}/send-now")

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "queued"  # the working bot takes it at its next step
    assert await _deliver_now(app, waiting)


async def test_only_its_sender_can(client: httpx.AsyncClient) -> None:
    org, chat = await _group_with_a_bot(client)
    waiting = await _queued(client, chat, "@sam draft the launch post")
    await _sign_in(client, "sara@acme.dev")

    response = await client.post(f"{org}/runs/{waiting}/send-now")

    assert response.status_code == 403
    assert response.json()["detail"] == "Only the person who sent a message can send it now."


async def test_a_message_already_being_answered_says_so(client: httpx.AsyncClient) -> None:
    org, chat = await _group_with_a_bot(client)
    waiting = await _queued(client, chat, "@sam draft the launch post")
    assert (await client.post(f"{org}/runs/{waiting}/cancel")).status_code == 200

    response = await client.post(f"{org}/runs/{waiting}/send-now")

    assert response.status_code == 409
    assert response.json()["detail"] == "This message isn't waiting any more."


async def test_a_message_for_a_bot_that_isnt_working_waits_its_turn(
    app_and_client: tuple[FastAPI, httpx.AsyncClient],
) -> None:
    """Sam works; the message is for Max. Only the bot it's for can read it at its next step."""
    app, client = app_and_client
    org, chat = await _group_with_a_bot(client)
    max_bot = (await client.post(f"{org}/bots", json={"name": "Max"})).json()
    added = await client.post(f"{chat}/participants", json={"botIds": [max_bot["id"]]})
    assert added.status_code in (200, 201), added.text
    await _working(app, await _queued(client, chat, "@sam draft the launch post"))
    waiting = await _queued(client, chat, "@max check the numbers")

    response = await client.post(f"{org}/runs/{waiting}/send-now")

    assert response.status_code == 409
    assert response.json()["detail"] == "The bot it's for isn't working in this chat now: it answers in its turn."
    assert not await _deliver_now(app, waiting)
