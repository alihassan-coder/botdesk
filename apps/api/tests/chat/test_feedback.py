"""Feedback on bots' replies: thumbs up or down with an optional note, one per person per reply, only in
chats you're in and only on a bot's reply; a bot's summary counts the last 30 days, with the notes for
owners and admins."""

import uuid
from typing import Any

import httpx
from sqlalchemy import select

from src.models import Message
from tests.conftest import TEST_SETTINGS, FakeProviders, api_client, sign_up
from tests.skills.test_skills import _member


async def _chat_with_a_reply(app: Any, client: httpx.AsyncClient) -> tuple[str, str, str, dict[str, Any]]:
    """Ali's DM with Scout, with one reply from Scout (written straight to the database)."""
    me = await sign_up(client)
    org = f"/api/v1/orgs/{me['organizations'][0]['id']}"
    bot = (await client.post(f"{org}/bots", json={"name": "Scout"})).json()
    thread = (await client.post(f"{org}/threads/dm", json={"botId": bot["id"]})).json()
    mine = (await client.post(f"{org}/threads/{thread['id']}/messages", json={"text": "Hi"})).json()
    async with app.state.sessionmaker() as db:
        own = await db.get(Message, uuid.UUID(mine["id"]))
        assert own is not None
        reply = Message(
            org_id=own.org_id,
            thread_id=own.thread_id,
            author_type="bot",
            author_id=uuid.UUID(bot["id"]),
            parts=[{"type": "text", "text": "Hello"}],
        )
        db.add(reply)
        await db.commit()
        reply_id = str(reply.id)
    return org, f"{org}/threads/{thread['id']}", reply_id, {"bot": bot, "mine": mine["id"]}


async def test_a_reply_is_rated_changed_and_taken_back() -> None:
    async with api_client(TEST_SETTINGS, FakeProviders()) as (app, client):
        _org, thread, reply, _extra = await _chat_with_a_reply(app, client)
        url = f"{thread}/messages/{reply}/feedback"

        down = await client.put(url, json={"rating": "down", "note": "  Missed the deadline  "})
        assert down.status_code == 200, down.text
        assert (down.json()["rating"], down.json()["note"]) == ("down", "Missed the deadline")
        up = await client.put(url, json={"rating": "up"})
        assert (up.json()["rating"], up.json()["note"]) == ("up", None)  # rating again replaces it
        assert [f["messageId"] for f in (await client.get(f"{thread}/feedback")).json()] == [reply]

        assert (await client.delete(url)).status_code == 204
        assert (await client.get(f"{thread}/feedback")).json() == []


async def test_only_a_bots_reply_in_your_own_chat_is_rated() -> None:
    async with api_client(TEST_SETTINGS, FakeProviders()) as (app, client):
        org, thread, reply, extra = await _chat_with_a_reply(app, client)
        own = await client.put(f"{thread}/messages/{extra['mine']}/feedback", json={"rating": "up"})
        assert own.status_code == 400  # your own message
        assert (
            await client.put(f"{thread}/messages/{uuid.uuid4()}/feedback", json={"rating": "up"})
        ).status_code == 404
        assert (await client.put(f"{thread}/messages/{reply}/feedback", json={"rating": "meh"})).status_code == 422

        await _member(client, org)  # Sara: not in Ali's DM
        refused = await client.put(f"{thread}/messages/{reply}/feedback", json={"rating": "up"})
        assert refused.status_code == 404
        assert (await client.get(f"{thread}/feedback")).status_code == 404


async def test_a_bots_summary_counts_and_its_notes_are_for_admins() -> None:
    async with api_client(TEST_SETTINGS, FakeProviders()) as (app, client):
        org, thread, reply, extra = await _chat_with_a_reply(app, client)
        await client.put(f"{thread}/messages/{reply}/feedback", json={"rating": "down", "note": "Wrong numbers"})
        summary = (await client.get(f"{org}/bots/{extra['bot']['id']}/feedback")).json()
        assert (summary["up"], summary["down"]) == (0, 1)
        assert [(n["note"], n["by"], n["rating"]) for n in summary["notes"]] == [
            ("Wrong numbers", "Ali Hassan", "down")
        ]

        await _member(client, org)
        as_member = (await client.get(f"{org}/bots/{extra['bot']['id']}/feedback")).json()
        assert (as_member["down"], as_member["notes"]) == (1, [])  # a note may quote a private chat
        assert (await client.get(f"{org}/bots/{uuid.uuid4()}/feedback")).status_code == 404


async def test_feedback_goes_with_its_reply() -> None:
    async with api_client(TEST_SETTINGS, FakeProviders()) as (app, client):
        _org, thread, reply, _extra = await _chat_with_a_reply(app, client)
        await client.put(f"{thread}/messages/{reply}/feedback", json={"rating": "up"})
        async with app.state.sessionmaker() as db:
            await db.delete(await db.get(Message, uuid.UUID(reply)))
            await db.commit()
            from src.models import MessageFeedback

            assert list(await db.scalars(select(MessageFeedback))) == []


async def test_a_reply_from_a_removed_bot_says_so() -> None:
    async with api_client(TEST_SETTINGS, FakeProviders()) as (app, client):
        _org, thread, reply, _extra = await _chat_with_a_reply(app, client)
        async with app.state.sessionmaker() as db:  # its replies in groups stay; here, straight to the database
            message = await db.get(Message, uuid.UUID(reply))
            assert message is not None
            message.author_id = uuid.uuid4()
            await db.commit()
        refused = await client.put(f"{thread}/messages/{reply}/feedback", json={"rating": "up"})
        assert refused.status_code == 400
        assert "removed" in refused.json()["detail"]
