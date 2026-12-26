"""Lessons (ADR 0062) on real Postgres, where changes of one bot's lessons really wait for each other: the room that
is left is counted, so two answers at once must not both take the last of it."""

import asyncio

import pytest
from fastapi import FastAPI

from src.runtime.lessons import ROOM_FOR_ONE
from tests.away.conftest import make_team
from tests.conftest import Postgres
from tests.lessons.conftest import DISCOUNT, School


@pytest.fixture
async def pg_school(pg: Postgres) -> School:
    app = FastAPI()
    app.state.runs = pg.runs
    return School(await make_team(app, pg.client))


async def test_two_yeses_at_once_dont_both_take_the_last_place(pg_school: School) -> None:
    for number in range(ROOM_FOR_ONE.most_lessons - 1):
        await pg_school.taught(f"Keep rule {number}.")
    last = [await pg_school.suggest("Write short emails."), await pg_school.suggest("Never call before ten.")]

    answers = await asyncio.gather(*(pg_school.answer(lesson) for lesson in last))

    assert sorted(answer.status_code for answer in answers) == [200, 409]
    assert len(await pg_school.kept()) == ROOM_FOR_ONE.most_lessons


async def test_two_clicks_on_yes_teach_it_once(pg_school: School) -> None:
    lesson = await pg_school.suggest()

    answers = await asyncio.gather(*(pg_school.answer(lesson) for _ in range(3)))

    assert sorted(answer.status_code for answer in answers) == [200, 409, 409]
    assert await pg_school.kept() == [DISCOUNT]
