"""People signing up at the same moment, on real Postgres: the name one of them takes is taken for the
others only when they come to save."""

import asyncio

import pytest

from tests.conftest import PASSWORD, Postgres, sign_up


@pytest.mark.parametrize(
    "names",
    [["Maya"] * 4, ["Maya Khan", "Maya Lee", "Maya Diaz", "Maya Novak"]],
    ids=["the-same-handle", "the-same-organization-address"],
)
async def test_people_with_the_same_name_can_sign_up_at_once(pg: Postgres, names: list[str]) -> None:
    accounts = await asyncio.gather(
        *(sign_up(pg.client, name=name, email=f"maya{n}@acme.dev") for n, name in enumerate(names))
    )
    assert len({me["user"]["handle"] for me in accounts}) == len(names)
    assert len({me["organizations"][0]["slug"] for me in accounts}) == len(names)


async def test_pressing_create_account_twice_makes_one_account(pg: Postgres) -> None:
    body = {"name": "Maya", "email": "maya@acme.dev", "password": PASSWORD}
    answers = await asyncio.gather(*(pg.client.post("/api/v1/auth/sign-up", json=body) for _ in range(2)))
    created, refused = sorted(answers, key=lambda answer: answer.status_code)
    assert created.status_code == 201, created.text
    assert refused.status_code == 409
    assert "already exists" in refused.json()["detail"]
