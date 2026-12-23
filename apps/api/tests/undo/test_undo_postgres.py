"""Undo (ADR 0051) when two people press it at the same moment, on real Postgres: it's done once, and the chat
hears of it once."""

import asyncio
from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete

from src.models import Connection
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
    assert len(await pg_desk.lines()) == 3


async def test_an_account_that_was_deleted_leaves_the_action_without_one(pg_desk: Desk) -> None:
    account = await pg_desk.connect()
    (book,) = await pg_desk.did("a book", account=account)
    async with pg_desk.team.db() as db:
        await db.execute(delete(Connection).where(Connection.id == account))
        await db.commit()
    await pg_desk.connect("Another shelf")
    assert states(await pg_desk.undone(book)) == ["kept"]
    assert pg_desk.shelf.asked == []
