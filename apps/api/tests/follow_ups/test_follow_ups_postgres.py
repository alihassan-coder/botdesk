"""Follow-ups on real Postgres (ADR 0054): two workers, one run; and every bot there already gets the tools."""

import asyncio
import uuid
from datetime import datetime, timedelta

from sqlalchemy import select

from src.core.database import utcnow
from src.models import FollowUp, Run
from src.services import follow_up_service
from tests.conftest import Postgres, sign_up


async def _due(pg: Postgres) -> tuple[FollowUp, datetime]:
    me = await sign_up(pg.client, name="Sara Khan", email="sara@acme.dev")
    org_id = me["organizations"][0]["id"]
    org = f"/api/v1/orgs/{org_id}"
    bot = (await pg.client.post(f"{org}/bots", json={"name": "Sam"})).json()
    thread = (await pg.client.post(f"{org}/threads/dm", json={"botId": bot["id"]})).json()
    now = utcnow()
    own = uuid.uuid4()
    follow_up = FollowUp(
        id=own,
        org_id=uuid.UUID(org_id),
        thread_id=uuid.UUID(thread["id"]),
        bot_id=uuid.UUID(bot["id"]),
        requester_id=uuid.UUID(me["user"]["id"]),
        title="Check whether Sara replied",
        instructions="Look for Sara's reply.",
        due_at=now - timedelta(minutes=1),
        timezone="Asia/Karachi",
        chain_id=own,
        most_times=follow_up_service.MAX_TIMES,
        security_level="read-only",
        set_key=str(own),
    )
    async with pg.runs.sessionmaker() as db:
        db.add(follow_up)
        await db.commit()
    return follow_up, now


async def test_two_workers_at_once_come_back_once(pg: Postgres) -> None:
    follow_up, now = await _due(pg)

    async def fire() -> follow_up_service.Fired:
        async with pg.runs.sessionmaker() as db:
            fired = await follow_up_service.fire_when_due(db, follow_up.id, now=now, settings=pg.runs.settings)
            await db.commit()
            return fired

    results = await asyncio.gather(fire(), fire(), fire())
    assert sum(fired.run is not None for fired in results) == 1
    async with pg.runs.sessionmaker() as db:
        (run,) = list(await db.scalars(select(Run)))
        assert (run.follow_up_id, run.security_level) == (follow_up.id, "read-only")


async def test_cancelled_while_it_comes_due_is_one_or_the_other(pg: Postgres) -> None:
    follow_up, now = await _due(pg)
    org = f"/api/v1/orgs/{follow_up.org_id}"

    async def fire() -> bool:
        async with pg.runs.sessionmaker() as db:
            fired = await follow_up_service.fire_when_due(db, follow_up.id, now=now, settings=pg.runs.settings)
            await db.commit()
            return fired.run is not None

    ran, cancelled = await asyncio.gather(fire(), pg.client.post(f"{org}/follow-ups/{follow_up.id}/cancel"))
    assert (cancelled.status_code == 200) != ran
    async with pg.runs.sessionmaker() as db:
        assert len(list(await db.scalars(select(Run)))) == int(ran)
