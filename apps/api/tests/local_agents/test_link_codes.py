"""Link codes (ADR 0052): a signed-in person makes one, and the `botdesk` command on a computer of theirs that is
always on uses it once, with no session, for that computer's own desktop token. A code that is wrong, used or
too old gets the same answer, so nobody learns anything by trying."""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select, update

from src.core.database import utcnow
from src.models.desktop import DesktopLinkCode
from tests.conftest import PASSWORD, TEST_SETTINGS, FakeProviders, api_client, sign_up
from tests.local_agents.conftest import Desk
from tests.local_agents.desktops import DESKTOP, DESKTOPS, agent, bearer, link, report

LINK_CODE = f"{DESKTOPS}/link-code"
LINK = f"{DESKTOP}/link"
MINI_PC = {"name": "mini-pc", "platform": "linux", "appVersion": "0.4.0"}
DOESNT_WORK = (
    "This link code doesn't work: it may be mistyped, used already, or older than 10 minutes. "
    "Make a new one in BotDesk, in Settings → Local agents."
)


@dataclass
class World:
    app: FastAPI
    client: httpx.AsyncClient  # Ali, signed in
    computer: httpx.AsyncClient  # his mini PC: no session

    async def new_code(self) -> str:
        made = await self.client.post(LINK_CODE)
        assert made.status_code == 201, made.text
        return str(made.json()["code"])

    async def use(self, code: str, **changes: Any) -> httpx.Response:
        return await self.computer.post(LINK, json={**MINI_PC, "code": code, **changes})

    async def saved(self) -> list[DesktopLinkCode]:
        async with self.app.state.sessionmaker() as db:
            return list(await db.scalars(select(DesktopLinkCode)))

    async def ten_minutes_later(self) -> None:
        async with self.app.state.sessionmaker() as db:
            await db.execute(update(DesktopLinkCode).values(expires_at=utcnow() - timedelta(seconds=1)))
            await db.commit()


@pytest.fixture
async def world(providers: FakeProviders) -> AsyncIterator[World]:
    async with api_client(TEST_SETTINGS, providers) as (app, client):
        await sign_up(client)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as computer:
            yield World(app, client, computer)


async def test_a_code_links_a_computer_that_is_always_on(world: World) -> None:
    made = (await world.client.post(LINK_CODE)).json()
    linked = await world.use(made["code"])

    assert linked.status_code == 201, linked.text
    desktop, token = linked.json()["desktop"], linked.json()["token"]
    assert (desktop["name"], desktop["platform"], desktop["alwaysOn"]) == ("mini-pc", "linux", True)
    assert token.startswith("bdd_") and desktop["tokenHint"] == token[-4:]
    # Its token is a desktop's, like the app's: its own routes, never a session.
    assert (await world.computer.get(DESKTOP, headers=bearer(token))).json()["id"] == desktop["id"]
    assert (await world.computer.get(DESKTOPS, headers=bearer(token))).status_code == 401
    listed = await world.client.get(DESKTOPS)
    assert [(d["id"], d["alwaysOn"]) for d in listed.json()["desktops"]] == [(desktop["id"], True)]
    assert token not in listed.text


async def test_the_desktop_app_isnt_an_always_on_computer(world: World) -> None:
    desktop, _ = await link(world.client)
    assert desktop["alwaysOn"] is False


async def test_a_wrong_a_used_and_an_expired_code_get_the_same_answer(world: World) -> None:
    used = await world.new_code()
    assert (await world.use(used)).status_code == 201
    late = await world.new_code()
    await world.ten_minutes_later()

    answers = [await world.use(code) for code in ("AAAA-BBBB-CCCC-DDDD", used, late, "", "not a code at all")]

    assert {(a.status_code, a.json()["detail"]) for a in answers} == {(400, DOESNT_WORK)}
    assert len({tuple(sorted(a.headers.keys())) for a in answers}) == 1
    assert len((await world.client.get(DESKTOPS)).json()["desktops"]) == 1


async def test_a_code_lasts_ten_minutes_and_only_its_hash_is_kept(world: World) -> None:
    made = (await world.client.post(LINK_CODE)).json()
    (kept,) = await world.saved()

    assert timedelta(minutes=9) < kept.expires_at - utcnow() <= timedelta(minutes=10)
    assert made["expiresAt"].startswith(kept.expires_at.strftime("%Y-%m-%dT%H:%M:%S"))
    assert len(kept.code_hash) == 64
    letters = made["code"].replace("-", "")
    assert len(letters) == 16  # 80 bits
    assert letters.lower() not in kept.code_hash.lower()


async def test_a_code_may_be_typed_by_hand(world: World) -> None:
    code = await world.new_code()
    assert (await world.use(f" {code.replace('-', '').lower()} ")).status_code == 201


async def test_a_new_code_ends_the_one_before(world: World) -> None:
    first, second = await world.new_code(), await world.new_code()

    assert len(await world.saved()) == 1
    assert (await world.use(first)).status_code == 400
    assert (await world.use(second)).status_code == 201


async def test_a_code_works_for_whoever_made_it_only(world: World) -> None:
    alis = await world.new_code()
    world.client.cookies.clear()
    await sign_up(world.client, name="Sara", email="sara@acme.dev")
    await world.new_code()  # hers doesn't end his

    assert (await world.use(alis)).status_code == 201

    assert (await world.client.get(DESKTOPS)).json() == {"desktops": []}


async def test_only_a_signed_in_person_makes_a_code(world: World) -> None:
    linked = (await world.use(await world.new_code())).json()

    assert (await world.computer.post(LINK_CODE)).status_code == 401
    assert (await world.computer.post(LINK_CODE, headers=bearer(linked["token"]))).status_code == 401


async def test_ten_computers_are_the_most_this_way_too(world: World) -> None:
    for number in range(9):
        await link(world.client, f"PC {number}")
    code = await world.new_code()
    tenth, _ = await link(world.client, "PC 10")

    refused = await world.use(code)
    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        "You can link up to 10 computers. Unlink one first.",
    )
    no_code = await world.client.post(LINK_CODE)
    assert (no_code.status_code, no_code.json()) == (refused.status_code, refused.json())

    # The refusal didn't use the code up.
    assert (await world.client.delete(f"{DESKTOPS}/{tenth['id']}")).status_code == 204
    assert (await world.use(code)).status_code == 201


async def test_guessing_codes_is_limited_per_address(world: World) -> None:
    code = await world.new_code()
    for _ in range(10):
        assert (await world.use("AAAA-BBBB-CCCC-DDDD")).status_code == 400

    refused = await world.use(code)  # even the right one, so a guess learns nothing

    assert refused.status_code == 429
    assert refused.headers["Retry-After"]
    assert refused.json()["detail"] == "Too many attempts. Try again in 1 minute."


async def test_a_new_password_ends_the_open_code(world: World) -> None:
    """Whoever made it may have been in the account without its owner."""
    code = await world.new_code()
    changed = await world.client.post(
        "/api/v1/auth/change-password", json={"currentPassword": PASSWORD, "newPassword": f"{PASSWORD}-2"}
    )
    assert changed.status_code < 300, changed.text

    assert (await world.use(code)).status_code == 400


async def test_a_computer_unlinks_itself_and_no_other(desk: Desk) -> None:
    """`botdesk unlink`: the turn it works on ends, and its token stops working."""
    laptop, laptops_token = await link(desk.client, "Ali's laptop")
    run_id = await desk.send(await desk.dm(), "Fix the failing test")
    await desk.take_turn()

    unlinked = await desk.client.delete(DESKTOP, headers=bearer(desk.token))
    assert unlinked.status_code == 204, unlinked.text
    await desk.idle()

    failed = await desk.run(run_id)
    assert (failed.status, failed.error) == ("failed", "Ali's PC was unlinked.")
    assert (await desk.client.get(DESKTOP, headers=bearer(desk.token))).status_code == 401
    assert (await desk.client.get(DESKTOP, headers=bearer(laptops_token))).status_code == 200
    assert [d["id"] for d in (await desk.client.get(DESKTOPS)).json()["desktops"]] == [laptop["id"]]


async def test_an_always_on_computer_reports_its_tools_like_any_other(world: World) -> None:
    token = (await world.use(await world.new_code())).json()["token"]
    reported = await report(world.computer, token, agent())
    assert (reported["alwaysOn"], reported["agents"][0]["status"]) == (True, "ready")
