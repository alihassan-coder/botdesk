from collections.abc import AsyncIterator

import pytest

from tests.conftest import TEST_SETTINGS, FakeProviders, api_client, sign_up
from tests.follow_ups.world import World


@pytest.fixture
async def world(providers: FakeProviders) -> AsyncIterator[World]:
    """Ali's bot Sam in their direct chat. Runs really run; the clock is the test's."""
    async with api_client(TEST_SETTINGS, providers) as (app, client):
        me = await sign_up(client)
        org = f"/api/v1/orgs/{me['organizations'][0]['id']}"
        bot = (await client.post(f"{org}/bots", json={"name": "Sam", "securityLevel": "autonomous"})).json()
        thread = (await client.post(f"{org}/threads/dm", json={"botId": bot["id"]})).json()
        world = World(app, client, org, bot["id"], f"{org}/threads/{thread['id']}")
        app.state.runs.enabled = True
        app.state.runs.follow_ups.now = lambda: world.now
        yield world
