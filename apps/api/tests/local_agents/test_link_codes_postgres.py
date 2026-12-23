"""Link codes (ADR 0052) when two callers come at the same moment, on real Postgres."""

import asyncio
from collections import Counter

import httpx

from tests.conftest import Postgres, sign_up
from tests.local_agents.desktops import DESKTOPS
from tests.local_agents.test_link_codes import LINK, LINK_CODE, MINI_PC


async def test_two_callers_with_the_same_code_never_both_get_a_token(pg: Postgres) -> None:
    await sign_up(pg.client)
    code = (await pg.client.post(LINK_CODE)).json()["code"]

    answers = await asyncio.gather(*(pg.client.post(LINK, json={**MINI_PC, "code": code}) for _ in range(6)))

    assert Counter(answer.status_code for answer in answers) == {201: 1, 400: 5}
    assert len((await pg.client.get(DESKTOPS)).json()["desktops"]) == 1


async def test_a_double_click_makes_two_codes_of_which_one_works(pg: Postgres) -> None:
    await sign_up(pg.client)

    made = await asyncio.gather(*(pg.client.post(LINK_CODE) for _ in range(5)))
    assert [answer.status_code for answer in made] == [201] * 5

    async def works(answer: httpx.Response) -> bool:
        used = await pg.client.post(LINK, json={**MINI_PC, "code": answer.json()["code"]})
        return used.status_code == 201

    assert [await works(answer) for answer in made].count(True) == 1
