"""Offers (ADR 0065) on real Postgres, where two presses at once really wait for each other."""

import asyncio

import pytest
from fastapi import FastAPI

from tests.away.conftest import make_team
from tests.conftest import Postgres
from tests.offers.conftest import FRI, KARACHI, THU, WED, Asking

pytestmark = pytest.mark.postgres


@pytest.fixture
async def pg_asking(pg: Postgres) -> Asking:
    app = FastAPI()
    app.state.runs = pg.runs
    asking = Asking(await make_team(app, pg.client))
    await asking.lives_in(KARACHI, asking.team.ali, asking.team.sara)
    return asking


async def test_two_presses_at_once_make_one_routine(pg_asking: Asking) -> None:
    offer = await pg_asking.an_offer()

    answers = await asyncio.gather(*(pg_asking.answer(offer) for _ in range(4)))

    assert [answer.status_code for answer in answers] == [200] * 4
    (routine,) = await pg_asking.routines()
    assert {answer.json()["routineId"] for answer in answers} == {routine["id"]}
    created = [part for each in await pg_asking.said() for part in each["parts"] if part["type"] == "routine-created"]
    assert len(created) == 1


async def test_yes_and_no_at_once_end_in_one_of_them(pg_asking: Asking) -> None:
    offer = await pg_asking.an_offer()

    yes, no = await asyncio.gather(pg_asking.answer(offer), pg_asking.answer(offer, "no"))

    assert yes.status_code == 200 and no.status_code in (200, 409)
    (card,) = await pg_asking.cards()  # a yes after a no counts, a no after a yes doesn't
    assert card["status"] == "accepted" and len(await pg_asking.routines()) == 1


async def test_it_goes_with_the_bot(pg_asking: Asking) -> None:
    offer = await pg_asking.an_offer()
    assert (await pg_asking.answer(offer)).status_code == 200
    removed = await pg_asking.team.client.delete(f"{pg_asking.org}/bots/{pg_asking.team.bot}")
    assert removed.status_code == 204, removed.text
    assert (await pg_asking.answer(offer)).status_code == 404


async def test_what_the_bot_wrote_by_itself_is_seen_here_too(pg_asking: Asking) -> None:
    await pg_asking.works_by_itself("2026-12-24 05:00")
    assert await pg_asking.offered(WED, THU, FRI) is None
