"""Undo (ADR 0051) when two people press it at the same moment, on real Postgres: it's done once, and the chat
hears of it once."""

import asyncio
import uuid
from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import utcnow
from src.core.errors import Conflict
from src.models import Connection, Run
from src.services import run_retry_service, undo_service
from src.services.undo_marks import CANT_GO_ON
from tests.away.conftest import make_team
from tests.conftest import Postgres
from tests.undo.conftest import Desk, Shelf, off, states


@pytest.fixture
async def pg_desk(pg: Postgres) -> AsyncIterator[Desk]:
    app = FastAPI()
    app.state.runs = pg.runs
    team = await make_team(app, pg.client)
    shelf = Shelf()
    pg.runs.registry.register(shelf.manifest())
    pg.runs.tool_access.transport = httpx.MockTransport(shelf.answer)
    yield Desk(team, shelf)


async def test_two_clicks_at_once_undo_it_once(pg_desk: Desk) -> None:
    pg_desk.shelf.says["a book"] = 0.3
    (book,) = await pg_desk.did("a book", account=await pg_desk.connect())
    answers = await asyncio.gather(*(pg_desk.undone(book) for _ in range(4)))
    assert off(pg_desk.shelf) == ["a book"]
    assert sorted({state for answer in answers for state in states(answer)}) in (["failed", "undone"], ["undone"])
    assert await pg_desk.lines() == ["Ali undid: a book put on the shelf"]
    (row,) = await pg_desk.rows()
    assert row["undo"] is None and row["undone"]["count"] == 1


async def test_two_rows_of_one_receipt_undone_together_both_count(pg_desk: Desk) -> None:
    """Each changes the same saved message: neither loses what the other wrote."""
    ids = await pg_desk.did("one", "two", "three", account=await pg_desk.connect())
    await asyncio.gather(*(pg_desk.undone(action_id) for action_id in ids))
    (row,) = await pg_desk.rows()
    assert (row["undo"], row["undone"]["count"]) == (None, 3)
    (item,) = (await pg_desk.team.report())["done"]
    assert [(action["undo"], action["undone"]["count"]) for action in item["actions"]] == [(None, 3)]
    assert len(await pg_desk.lines()) == 3


async def _continue(desk: Desk, db: AsyncSession) -> bool:
    (run,) = await db.scalars(select(Run))
    runs = desk.team.app.state.runs
    return await run_retry_service.carry_on(
        db, run, user_id=desk.team.ali, saved_step=True, registry=runs.registry, settings=runs.settings
    )


async def test_continue_waits_for_an_undo_that_is_being_claimed(pg_desk: Desk) -> None:
    (book,) = await pg_desk.did("a book", account=await pg_desk.connect(), error_code="limit", steps_used=3)
    async with pg_desk.team.db() as undoing, pg_desk.team.db() as going_on:
        (one,) = await undo_service.asked_for(
            undoing,
            org_id=pg_desk.team.org_id,
            user_id=pg_desk.team.ali,
            action_ids=[uuid.UUID(book)],
            registry=pg_desk.team.app.state.runs.registry,
        )
        assert await undo_service.not_yet(undoing, one) is None
        assert await undo_service.claim(undoing, one.call.id, user_id=pg_desk.team.ali, now=utcnow())
        pressed = asyncio.create_task(_continue(pg_desk, going_on))
        await asyncio.sleep(0.3)
        assert not pressed.done()
        await undoing.commit()
        with pytest.raises(Conflict, match=CANT_GO_ON):
            await pressed


async def test_an_undo_waits_for_a_continue_that_is_being_saved(pg_desk: Desk) -> None:
    (book,) = await pg_desk.did("a book", account=await pg_desk.connect(), error_code="limit", steps_used=3)
    async with pg_desk.team.db() as going_on:
        assert await _continue(pg_desk, going_on)
        pressed = asyncio.create_task(pg_desk.undone(book))
        await asyncio.sleep(0.5)
        assert not pressed.done()
        await going_on.commit()
        (result,) = (await pressed)["results"]
    assert (result["state"], result["detail"]) == ("failed", undo_service.STILL_WORKING)
    assert pg_desk.shelf.asked == []


async def test_an_account_that_was_deleted_leaves_the_action_without_one(pg_desk: Desk) -> None:
    account = await pg_desk.connect()
    (book,) = await pg_desk.did("a book", account=account)
    async with pg_desk.team.db() as db:
        await db.execute(delete(Connection).where(Connection.id == account))
        await db.commit()
    await pg_desk.connect("Another shelf")
    assert states(await pg_desk.undone(book)) == ["kept"]
    assert pg_desk.shelf.asked == []
