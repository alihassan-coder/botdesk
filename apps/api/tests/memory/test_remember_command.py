"""`/remember` through the API: the bot reads what to remember, and when its memory is off it reads
that nothing will be saved, so it never claims otherwise. Saving itself is the usual end-of-run
memory step (runtime/graph/reply.py), which these SQLite tests don't run."""

import uuid

from src.services import run_service
from tests.conftest import TEST_SETTINGS, FakeProviders, api_client, sign_up


async def _reads_for(providers: FakeProviders, *, memory_on: bool) -> str:
    async with api_client(TEST_SETTINGS, providers) as (app, client):
        me = await sign_up(client)
        org = f"/api/v1/orgs/{me['organizations'][0]['id']}"
        bot = (await client.post(f"{org}/bots", json={"name": "Scout"})).json()
        if not memory_on:
            changed = await client.patch(f"{org}/bots/{bot['id']}", json={"memoryEnabled": False})
            assert changed.status_code == 200, changed.text
        thread = (await client.post(f"{org}/threads/dm", json={"botId": bot["id"]})).json()
        sent = await client.post(
            f"{org}/threads/{thread['id']}/messages", json={"text": "/remember I like short replies"}
        )
        assert sent.status_code == 201, sent.text
        async with app.state.sessionmaker() as db:
            context = await run_service.run_context(db, uuid.UUID(sent.json()["runIds"][0]))
            await db.commit()
        return context.history[-1].text


async def test_the_bot_reads_what_to_remember(providers: FakeProviders) -> None:
    text = await _reads_for(providers, memory_on=True)
    assert "I like short replies" in text and "turned off" not in text


async def test_with_memory_off_the_bot_says_nothing_will_be_saved(providers: FakeProviders) -> None:
    text = await _reads_for(providers, memory_on=False)
    assert "turned off" in text and "nothing will be saved" in text
