"""What the card says stays true (ADR 0065) is what's true for this bot and this person: "It still asks you before it
sends" wasn't, once somebody had pressed "Always allow"."""

import uuid
from typing import Any

import pytest
from sqlalchemy import update

from src.core.database import utcnow
from src.models import ApprovalRule, Bot, Connection, Desktop, Organization
from tests.offers.conftest import Asking


async def facts(asking: Asking) -> tuple[str, list[str], str | None]:
    (card,) = await asking.cards()
    return card["securityLevel"], card["withoutAsking"], card["computerAgent"]


async def set_bot(asking: Asking, **values: Any) -> None:
    async with asking.team.db() as db:
        await db.execute(update(Bot).where(Bot.id == asking.team.bot).values(**values))
        await db.commit()


def rule(asking: Asking, tool: str = "demo.send_email", **more: Any) -> ApprovalRule:
    team = asking.team
    return ApprovalRule(org_id=team.org_id, bot_id=team.bot, tool_name=tool, **{"created_by": team.ali, **more})


def account(asking: Asking, label: str, **owner: Any) -> Connection:
    return Connection(
        id=uuid.uuid4(), org_id=asking.team.org_id, connector_id="demo", auth_type="api_key", account_label=label,
        account_ref=label, **owner,
    )  # fmt: skip


async def test_it_asks_when_nothing_was_always_allowed(asking: Asking) -> None:
    await set_bot(asking, security_level="ask-before-acting")
    await asking.an_offer()
    assert await facts(asking) == ("ask-before-acting", [], None)


async def test_what_was_always_allowed_it_does_without_asking(asking: Asking) -> None:
    await set_bot(asking, security_level="ask-before-acting")
    offer = await asking.an_offer()
    sales = account(asking, "sales@acme.dev", owner_kind="org")
    await asking.team.add(
        rule(asking),
        sales,
        rule(asking, connection_id=sales.id),
        rule(asking, "sandbox.run_command", command_prefix="git status"),
        rule(asking, "gone.tool"),
    )

    level, without_asking, _ = await facts(asking)

    assert level == "ask-before-acting"
    assert without_asking[:2] == ["Send an email", "Send an email (sales@acme.dev)"]
    assert "gone.tool" not in " ".join(without_asking)
    assert (await asking.answer(offer, "no")).json()["withoutAsking"] == without_asking


async def test_not_what_a_colleague_allowed_on_their_account_or_computer(asking: Asking) -> None:
    team = asking.team
    await set_bot(asking, security_level="ask-before-acting")
    await asking.an_offer()
    saras = account(asking, "sara@acme.dev", owner_kind="member", owner_user_id=team.sara)
    alis = account(asking, "ali@acme.dev", owner_kind="member", owner_user_id=team.ali)
    pcs = [
        Desktop(
            id=uuid.uuid4(), user_id=who, name=name, platform="win32", app_version="0.3.0", token_hash=name,
            token_hint="1234", last_seen_at=utcnow(),
        )
        for who, name in ((team.ali, "Ali's PC"), (team.sara, "Sara's Mac"))
    ]  # fmt: skip
    allowed = {
        "local.claude-code.Bash": "pnpm test",
        "local.claude-code.browser.send": "POST shop.example.com/api/cart",  # by a page in its browser (ADR 0064)
    }
    rules = [
        rule(asking, tool, command_prefix=covers, created_by=pc.user_id, desktop_id=pc.id)
        for tool, covers in allowed.items()
        for pc in pcs
    ]
    await team.add(saras, alis, *pcs, rule(asking, connection_id=saras.id), rule(asking, connection_id=alis.id), *rules)
    _, without_asking, _ = await facts(asking)
    assert len(without_asking) == 3
    assert "Send an email (ali@acme.dev)" in without_asking
    assert "Let pages in its browser send POST shop.example.com/api/cart (Ali's PC)" in without_asking
    (command,) = [each for each in without_asking if "pnpm test" in each]
    assert "Ali's PC" in command


@pytest.mark.parametrize(
    ("bots", "ceiling", "level"),
    [
        ("autonomous", "full-access", "autonomous"),
        ("autonomous", "ask-before-acting", "ask-before-acting"),
        ("full-access", "full-access", "full-access"),
        ("ask-before-acting", "read-only", "read-only"),
    ],
)
async def test_the_strictest_level_counts(asking: Asking, bots: str, ceiling: str, level: str) -> None:
    await set_bot(asking, security_level=bots)
    async with asking.team.db() as db:
        await db.execute(
            update(Organization).where(Organization.id == asking.team.org_id).values(max_security_level=ceiling)
        )
        await db.commit()
    await asking.an_offer()
    await asking.team.add(rule(asking))
    allowed = ["Send an email"] if level == "ask-before-acting" else []
    assert await facts(asking) == (level, allowed, None)
