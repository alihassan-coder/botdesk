"""What the card says stays true (ADR 0065) is what's true for this bot and this person: "It still asks you before it
sends" wasn't, once somebody had pressed "Always allow"."""

import uuid
from typing import Any

import pytest
from sqlalchemy import update

from src.core.database import utcnow
from src.models import ApprovalRule, Bot, BotTool, Connection, Desktop, Organization
from tests.offers.conftest import EMAILS, FRI, THU, WED, Asking


async def facts(asking: Asking) -> tuple[str, list[str], str | None]:
    (card,) = await asking.cards()
    return card["securityLevel"], card["withoutAsking"], card["computerAgent"]


async def set_bot(asking: Asking, **values: Any) -> None:
    async with asking.team.db() as db:
        await db.execute(update(Bot).where(Bot.id == asking.team.bot).values(**values))
        await db.commit()


def rule(asking: Asking, tool: str = "demo.send_email", **more: Any) -> ApprovalRule:
    team = asking.team
    return ApprovalRule(org_id=team.org_id, tool_name=tool, **{"bot_id": team.bot, "created_by": team.ali, **more})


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


def alis_computer(asking: Asking) -> Desktop:
    return Desktop(
        id=uuid.uuid4(), user_id=asking.team.ali, name="Ali's PC", platform="win32", app_version="0.3.0",
        token_hash="alis", token_hint="1234", last_seen_at=utcnow(),
    )  # fmt: skip


async def test_on_autonomous_it_names_what_only_a_rule_lets_it_do_on_their_computer(asking: Asking) -> None:
    """A command there asks at this level too, unless they always allowed it. Sending an email doesn't."""
    await set_bot(asking, security_level="autonomous")
    await asking.an_offer()
    pc = alis_computer(asking)
    here = {"desktop_id": pc.id}
    await asking.team.add(
        pc,
        rule(asking),
        rule(asking, "local.claude-code.Bash", command_prefix="pnpm test", **here),
        rule(asking, "local.claude-code.browser.send", command_prefix="POST shop.example.com/api/cart", **here),
    )
    level, without_asking, _ = await facts(asking)
    assert level == "autonomous"
    assert ["pnpm test" in each or "shop.example.com" in each for each in without_asking] == [True, True]


# The teammates it asks


async def teammates(asking: Asking) -> tuple[dict[str, list[str]], bool]:
    (card,) = await asking.cards()
    return {each["name"]: each["withoutAsking"] for each in card["teammates"]}, card["otherTeammates"]


async def an_offer_with(asking: Asking, *helpers: uuid.UUID) -> None:
    """Asked three mornings; on the last one it gave a part of the work to these teammates."""
    await asking.asked(WED, THU)
    last = await asking.asks(FRI, EMAILS)
    for helper in helpers:
        await asking.hands_on(last, helper)
    assert await asking.ends(last, FRI)


async def test_a_teammate_that_worked_on_it_is_named_with_what_it_does_without_asking(asking: Asking) -> None:
    """Scout asks before it acts and gives the sending to Sales, who may always send an email."""
    sales, legal = await asking.teammate(), await asking.teammate("Legal")
    await asking.team.add(rule(asking, bot_id=sales))
    await an_offer_with(asking, sales, legal)
    assert await facts(asking) == ("ask-before-acting", [], None)
    assert await teammates(asking) == ({"Sales": ["Send an email"]}, False)


async def test_so_is_one_that_a_teammate_asked(asking: Asking) -> None:
    sales, press = await asking.teammate(), await asking.teammate("Press")
    await asking.team.add(rule(asking, bot_id=press))
    await asking.asked(WED, THU)
    last = await asking.asks(FRI, EMAILS)
    await asking.hands_on(await asking.hands_on(last, sales), press)
    assert await asking.ends(last, FRI)
    assert await teammates(asking) == ({"Press": ["Send an email"]}, False)


async def test_one_that_did_not_work_on_it_could_the_next_time(asking: Asking) -> None:
    """Nobody knows whom it asks tomorrow: the card can't say that it's all asked first."""
    sales, press = await asking.teammate(), await asking.teammate("Press")
    await asking.team.add(rule(asking, bot_id=sales), rule(asking, bot_id=press))
    await an_offer_with(asking, sales)
    assert await teammates(asking) == ({"Sales": ["Send an email"]}, True)


@pytest.mark.parametrize("why", ["no rule", "it only reads", "the bot only reads", "a colleague's", "asks nobody"])
async def test_a_teammate_that_does_nothing_without_asking(asking: Asking, why: str) -> None:
    team = asking.team
    sales = await asking.teammate(security_level="read-only" if why == "it only reads" else "ask-before-acting")
    rows: list[Any] = [] if why == "no rule" else [rule(asking, bot_id=sales)]
    if why == "a colleague's":
        saras = account(asking, "sara@acme.dev", owner_kind="member", owner_user_id=team.sara)
        rows = [saras, rule(asking, bot_id=sales, connection_id=saras.id)]
    if why == "the bot only reads":
        await set_bot(asking, security_level="read-only")
    await team.add(*rows)
    if why == "asks nobody":  # its Team tool was switched off since
        async with team.db() as db:
            await db.execute(update(BotTool).where(BotTool.plugin_id == "team").values(enabled=False))
            await db.commit()
    await an_offer_with(asking, sales)
    assert await teammates(asking) == ({}, False)


async def test_of_a_teammate_on_autonomous_only_what_the_level_leaves_out(asking: Asking) -> None:
    """The card says already that things are sent and changed without asking."""
    await set_bot(asking, security_level="autonomous")
    sales, pc = await asking.teammate(security_level="autonomous"), alis_computer(asking)
    command = rule(asking, "local.claude-code.Bash", bot_id=sales, desktop_id=pc.id, command_prefix="pnpm test")
    await asking.team.add(pc, rule(asking, bot_id=sales), command)
    await an_offer_with(asking, sales)
    ((name, (said,)),) = (await teammates(asking))[0].items()
    assert name == "Sales" and "pnpm test" in said
