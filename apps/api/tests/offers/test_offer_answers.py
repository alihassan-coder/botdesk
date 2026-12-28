"""Answering an offer (ADR 0065): a yes is an ordinary routine of the person who asked, made once."""

import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import func, select

from src.core.database import utcnow
from src.models import Bot, Message, Offer, Run
from src.services import routine_service, thread_service
from tests.conftest import TEST_SETTINGS
from tests.offers.conftest import EMAILS, KARACHI, Asking


async def test_yes_makes_the_routine_the_card_described(asking: Asking) -> None:
    offer = await asking.an_offer()

    answered = await asking.answer(offer)

    assert answered.status_code == 200, answered.text
    (routine,) = await asking.routines()
    assert answered.json()["status"] == "accepted" and answered.json()["routineId"] == routine["id"]
    assert (routine["name"], routine["instructions"]) == (EMAILS, EMAILS)
    assert (routine["cron"], routine["timezone"], routine["enabled"]) == ("0 9 * * 1-5", KARACHI, True)
    assert routine["createdBy"] == str(asking.team.ali) and routine["botId"] == str(asking.team.bot)
    said = [part for message in await asking.said() for part in message["parts"]]
    assert {"type": "routine-created", "routineId": routine["id"], "name": EMAILS} in said


async def test_it_really_runs_at_that_time_with_those_words(asking: Asking) -> None:
    """In their own chat with the bot, also when they talk to it from Slack since (ADR 0063)."""
    await asking.answer(await asking.an_offer())
    async with asking.team.db() as db:
        scout = await db.get_one(Bot, asking.team.bot)
        await thread_service.begin_dm(db, user_id=asking.team.ali, bot=scout, title="Lisbon", began_in="slack")
        await db.commit()
    (routine,) = await asking.routines()
    due = datetime.fromisoformat(routine["nextRunAt"])
    assert due > utcnow() and (due + timedelta(hours=5)).strftime("%H:%M") == "09:00"  # Karachi

    routine_id = uuid.UUID(routine["id"])
    async with asking.team.db() as db:
        assert await routine_service.due(db, due - timedelta(seconds=1)) == []
        assert await routine_service.due(db, due) == [routine_id]
        fired = await routine_service.fire_on_schedule(db, routine_id, now=due, settings=TEST_SETTINGS)
        await db.commit()
        assert fired.run is not None
        run = await db.get_one(Run, fired.run.id)
        assert (run.requester_id, run.thread_id) == (asking.team.ali, asking.team.alis_chat)
        trigger = await db.get_one(Message, run.trigger_message_id)
        assert [part["instructions"] for part in trigger.parts if "instructions" in part] == [EMAILS]


async def test_pressed_twice_it_is_one_routine(asking: Asking) -> None:
    offer = await asking.an_offer()
    first, second = await asking.answer(offer), await asking.answer(offer)
    assert (first.status_code, second.status_code) == (200, 200)
    assert first.json() == second.json()
    assert len(await asking.routines()) == 1


async def test_changed_first(asking: Asking) -> None:
    offer = await asking.an_offer()
    changed = {
        "botId": str(asking.team.bot),
        "name": "Inbox",
        "instructions": "Summarise my new emails, the urgent ones first.",
        "cron": "0 7 * * *",
        "timezone": KARACHI,
        "securityLevel": "ask-before-acting",
    }
    answered = await asking.answer(offer, routine=changed)
    assert answered.status_code == 200, answered.text
    (routine,) = await asking.routines()
    assert {key: routine[key] for key in changed} == changed


@pytest.mark.parametrize("wrong", [{"cron": "every day"}, {"timezone": "Mars/Base"}, {"botId": str(uuid.uuid4())}])
async def test_what_a_routine_cant_be_leaves_the_offer_open(asking: Asking, wrong: dict[str, str]) -> None:
    offer = await asking.an_offer()
    changed = {"botId": str(asking.team.bot), "name": "Inbox", "instructions": EMAILS, "cron": "0 7 * * *"}
    answered = await asking.answer(offer, routine={**changed, "timezone": KARACHI, **wrong})
    assert answered.status_code == 400, answered.text
    assert await asking.routines() == []
    assert (await asking.cards())[0]["status"] == "open"


async def test_no_and_then_yes_after_all(asking: Asking) -> None:
    offer = await asking.an_offer()
    declined = await asking.answer(offer, "no")
    assert (declined.json()["status"], declined.json()["routineId"]) == ("declined", None)
    assert (await asking.answer(offer, "no")).json() == declined.json()
    assert await asking.routines() == []

    assert (await asking.answer(offer)).json()["status"] == "accepted"
    assert len(await asking.routines()) == 1
    after_all = await asking.answer(offer, "no")
    assert after_all.status_code == 409
    assert "Routines" in after_all.json()["detail"]


async def test_nobody_else_sees_or_answers_it(asking: Asking) -> None:
    offer = await asking.an_offer()
    await asking.team.sign_in("sara@acme.dev")
    params = {"threadId": str(asking.team.alis_chat)}
    assert (await asking.team.client.get(f"{asking.org}/offers", params=params)).status_code == 404
    for answer in ("yes", "no"):
        assert (await asking.answer(offer, answer)).status_code == 404


@pytest.mark.parametrize(("enabled", "says"), [(True, "Nothing new was made"), (False, "Switch it on")])
async def test_the_same_routine_made_by_hand_meanwhile(asking: Asking, enabled: bool, says: str) -> None:
    offer = await asking.an_offer()
    await asking.makes_a_routine(
        name="My mails", instructions="Please summarise yesterdays new emails", enabled=enabled
    )

    answered = await asking.answer(offer)

    assert (answered.status_code, answered.json()["code"]) == (409, "offer_done_already")
    assert "My mails" in answered.json()["detail"] and says in answered.json()["detail"]
    assert len(await asking.routines()) == 1
    assert (await asking.cards())[0]["status"] == "open"  # so "No thanks" still works


async def test_the_bot_was_removed_meanwhile(asking: Asking) -> None:
    offer = await asking.an_offer()
    assert (await asking.team.client.delete(f"{asking.org}/bots/{asking.team.bot}")).status_code == 204
    answered = await asking.answer(offer)
    assert answered.status_code == 404
    assert "removed" in answered.json()["detail"]


async def test_they_left_the_team(asking: Asking) -> None:
    await asking.asked("2026-12-23 09:05", "2026-12-24 09:05", by=asking.team.sara)
    last = await asking.asks("2026-12-25 09:05", by=asking.team.sara)
    offer = await asking.ends(last, "2026-12-25 09:05")
    assert offer is not None
    removed = await asking.team.client.delete(f"{asking.org}/members/{asking.team.sara}")
    assert removed.status_code == 204, removed.text

    await asking.team.sign_in("sara@acme.dev")
    assert (await asking.answer(offer)).status_code in (403, 404)
    async with asking.team.db() as db:
        assert await db.scalar(select(func.count()).select_from(Offer)) == 0
    assert await asking.ends(last, "2026-12-25 09:05") is None  # nobody is there to ask


async def test_the_card_stays_when_the_routine_is_removed(asking: Asking) -> None:
    offer = await asking.an_offer()
    routine = (await asking.answer(offer)).json()["routineId"]
    assert (await asking.team.client.delete(f"{asking.org}/routines/{routine}")).status_code == 204
    (card,) = await asking.cards()
    assert (card["id"], card["status"], card["routineId"]) == (offer, "accepted", None)


@pytest.mark.parametrize(
    "by_hand",
    [
        {"instructions": "Scout, every morning summarise all new emails from yesterday, the urgent ones first."},
        {"name": "Yesterday's new emails", "instructions": "Summarise them."},
        {"instructions": "Hi @scout, summarise yesterday's new emails", "enabled": False},
    ],
)
async def test_a_yes_never_makes_a_second_one(asking: Asking, by_hand: dict[str, str]) -> None:
    """Made by hand in other words since the offer: seen the same way as before one is made."""
    offer = await asking.an_offer("Scout, summarise yesterday's new emails")
    made = await asking.makes_a_routine(**by_hand)
    answered = await asking.answer(offer)
    assert (answered.status_code, answered.json()["code"]) == (409, "offer_done_already")
    assert made["name"] in answered.json()["detail"]
    assert [each["id"] for each in await asking.routines()] == [made["id"]]
