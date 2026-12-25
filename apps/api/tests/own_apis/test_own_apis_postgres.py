"""An own API changed while somebody gives it to a bot (ADR 0060), on real Postgres, where a row's lock says who goes
first. Skipped without TEST_DATABASE_URL."""

import asyncio
import uuid
from typing import Any

from sqlalchemy import func, select

from src.models import BotTool, OwnApi
from src.services import own_api_service
from tests.conftest import PASSWORD, Postgres, sign_up


def an_app(org_id: uuid.UUID) -> OwnApi:
    return OwnApi(
        org_id=org_id,
        short_id=uuid.uuid4().hex[:8],
        name="Acme shop",
        address="https://api.acme.dev/v1",
        about="",
        key_kind="none",
        docs_kind="none",
        operations=[],
        operation_count=0,
        operations_left_out=0,
    )


async def a_team(pg: Postgres) -> tuple[uuid.UUID, str, str]:
    """Ali's organization, its address, and the address of Scout's tools. Sara is a member; Ali is signed in."""
    org_id = uuid.UUID((await sign_up(pg.client))["organizations"][0]["id"])
    org = f"/api/v1/orgs/{org_id}"
    bot = (await pg.client.post(f"{org}/bots", json={"name": "Scout"})).json()
    invite = await pg.client.post(f"{org}/invitations", json={"email": "sara@acme.dev", "role": "member"})
    await sign_up(pg.client, name="Sara", email="sara@acme.dev")
    token = invite.json()["inviteUrl"].rsplit("/", 1)[1]
    assert (await pg.client.post("/api/v1/invitations/accept", json={"token": token})).status_code == 200
    await sign_in(pg, "ali@acme.dev")
    return org_id, org, f"{org}/bots/{bot['id']}/tools"


async def sign_in(pg: Postgres, email: str) -> None:
    pg.client.cookies.clear()
    response = await pg.client.post("/api/v1/auth/sign-in", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text


def switched_on(api: OwnApi) -> dict[str, Any]:
    return {"plugins": [{"pluginId": api.plugin_id, "enabled": True, "connectionId": None}]}


async def test_a_member_cant_give_a_bot_an_app_that_is_getting_its_first_key(pg: Postgres) -> None:
    org_id, _, tools = await a_team(pg)
    api = an_app(org_id)
    async with pg.runs.sessionmaker() as db:
        db.add(api)
        await db.commit()
    await sign_in(pg, "sara@acme.dev")

    async with pg.runs.sessionmaker() as db:  # Ali saves the key: every bot has lost the app, not committed yet
        changing = await own_api_service.get_api(db, org_id, api.id, for_update=True)
        changing.key_kind, changing.encrypted_key = "bearer", "sealed"
        await db.flush()
        asked = asyncio.create_task(pg.client.put(tools, json=switched_on(api)))
        await asyncio.sleep(0.5)
        assert not asked.done()
        await db.commit()

    assert (await asked).status_code == 403
    async with pg.runs.sessionmaker() as db:
        assert await db.scalar(select(func.count(BotTool.id)).where(BotTool.plugin_id == api.plugin_id)) == 0


async def test_an_app_removed_while_it_is_switched_on_leaves_nothing_behind(pg: Postgres) -> None:
    org_id, org, tools = await a_team(pg)
    for _ in range(5):
        api = an_app(org_id)
        async with pg.runs.sessionmaker() as db:
            db.add(api)
            await db.commit()
        assert (await pg.client.put(tools, json=switched_on(api))).status_code == 200

        switched, removed = await asyncio.gather(
            pg.client.put(tools, json=switched_on(api)), pg.client.delete(f"{org}/own-apis/{api.id}")
        )

        assert removed.status_code == 204, removed.text
        assert switched.status_code in (200, 404), switched.text
        async with pg.runs.sessionmaker() as db:
            assert await db.scalar(select(func.count(BotTool.id)).where(BotTool.plugin_id == api.plugin_id)) == 0
