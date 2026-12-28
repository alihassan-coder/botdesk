"""When BotDesk offers to do something by itself (ADR 0065), and when it keeps quiet."""

import uuid
from typing import Any

import pytest
from sqlalchemy import update

from src.models import Approval, FollowUp, Offer, Run, Thread
from src.services import offer_signals
from tests.offers.conftest import EMAILS, FRI, KARACHI, MON, THU, TUE, WED, Asking, at

NEXT_MON, NEXT_TUE, NEXT_WED = (f"2026-12-{day} 09:05" for day in (28, 29, 30))
MEETINGS = "List the meetings I have today"


async def test_after_the_third_morning_it_asks(asking: Asking) -> None:
    offer = await asking.offered(WED, THU, FRI)

    (card,) = await asking.cards()
    assert card["id"] == offer
    assert (card["status"], card["words"], card["name"]) == ("open", EMAILS, EMAILS)
    assert (card["cron"], card["timezone"]) == ("0 9 * * 1-5", KARACHI)
    assert [each[:16] for each in card["askedAt"]] == ["2026-12-23T04:05", "2026-12-24T04:05", "2026-12-25T04:05"]
    last = (await asking.said())[-1]
    assert last["author"]["type"] == "system"
    assert {"type": "offer", "offerId": offer} in last["parts"]


async def test_not_after_the_second(asking: Asking) -> None:
    assert await asking.offered(THU, FRI) is None


async def test_the_words_are_the_last_message_letter_for_letter(asking: Asking) -> None:
    await asking.asked(WED, text="hi Scout, sumarise yesterdays new emails please")
    await asking.asked(THU)
    last = "Hey, summarize yesterday\u2019s  new e-mails \u2013 thanks!"
    assert await asking.offered(FRI, text=last)
    (card,) = await asking.cards()
    assert (card["words"], card["name"]) == (last, "Summarize yesterday's new e-mails")


async def test_every_week_on_the_same_day(asking: Asking) -> None:
    assert await asking.offered("2026-12-11 16:40", "2026-12-18 17:10", "2026-12-25 16:50")
    assert (await asking.cards())[0]["cron"] == "30 16 * * 5"


async def test_it_needs_to_know_their_time(asking: Asking) -> None:
    await asking.lives_in(None, asking.team.ali)
    assert await asking.offered(WED, THU, FRI) is None


@pytest.mark.parametrize(
    "how_it_went", [{"status": "failed"}, {"status": "cancelled"}, {"status": "succeeded", "error_code": "limit"}]
)
async def test_not_when_one_of_them_went_wrong(asking: Asking, how_it_went: dict[str, Any]) -> None:
    await asking.asked(TUE, WED)
    await asking.asks(THU, **how_it_went)
    assert await asking.offered(FRI) is None


async def test_what_worked_when_tried_again_went_well(asking: Asking) -> None:
    await asking.asked(WED)
    failed = await asking.asks(THU, status="failed")
    async with asking.team.db() as db:
        run = await db.get_one(Run, failed)
        again = Run(
            org_id=run.org_id,
            bot_id=run.bot_id,
            thread_id=run.thread_id,
            trigger_message_id=run.trigger_message_id,
            requester_id=run.requester_id,
            status="succeeded",
            max_steps=10,
            max_seconds=60,
            created_at=at("2026-12-24 09:30"),
        )
        db.add(again)
        await db.commit()
    assert await asking.offered(FRI)


async def test_not_when_they_undid_what_it_did(asking: Asking) -> None:
    await asking.asked(WED)
    thursday = await asking.asks(THU)
    call = asking.team.call(thursday, "gmail.archive", "write", "succeeded", at=at(THU), undo_state="undone")
    await asking.team.add(call)
    assert await asking.offered(FRI) is None


async def _denied(asking: Asking, run_id: uuid.UUID, note: str | None = None) -> None:
    denied = await asking.team.approval(run_id, asking.team.alis_chat)
    async with asking.team.db() as db:
        await db.execute(update(Approval).where(Approval.id == denied).values(status="denied", note=note))
        await db.commit()


@pytest.mark.parametrize("note", [None, "Not to Sara"])
async def test_not_when_they_said_no_to_something_in_it(asking: Asking, note: str | None) -> None:
    await asking.asked(WED)
    await _denied(asking, await asking.asks(THU), note)
    assert await asking.offered(FRI) is None


async def test_nor_when_the_no_was_to_a_teammate_it_asked_or_the_first_try(asking: Asking) -> None:
    team = asking.team
    await asking.asked(WED)
    thursday = await asking.asks(THU, status="failed")
    async with team.db() as db:
        first = await db.get_one(Run, thursday)
        more = {
            "org_id": team.org_id, "bot_id": team.bot, "thread_id": team.alis_chat, "requester_id": team.ali,
            "status": "succeeded", "max_steps": 10, "max_seconds": 60, "created_at": at("2026-12-24 09:30"),
        }  # fmt: skip
        again = Run(id=uuid.uuid4(), trigger_message_id=first.trigger_message_id, **more)
        asked = Run(id=uuid.uuid4(), parent_run_id=first.id, hop=1, **more)
        db.add_all([again, asked])
        await db.flush()
        asks_too = Run(id=uuid.uuid4(), parent_run_id=asked.id, hop=2, **more)
        db.add(asks_too)
        await db.commit()
    friday = await asking.asks(FRI)
    await _denied(asking, asks_too.id)
    assert await asking.ends(friday, FRI) is None


async def test_not_in_the_middle_of_a_conversation(asking: Asking) -> None:
    """Only the first of the three began something new; the others may lean on what was said just before."""
    await asking.asked("2026-12-24 08:50", "2026-12-25 08:50", text="Good morning")
    assert await asking.offered(WED, THU, FRI) is None


async def test_one_of_them_may_be_in_a_conversation(asking: Asking) -> None:
    await asking.asked("2026-12-24 08:50", text="Good morning")
    await asking.says("2026-12-25 09:00", "You're back", author="system")  # nobody said that
    assert await asking.offered(WED, THU, FRI)


@pytest.mark.parametrize(("days", "offers"), [(["23", "24", "25"], False), (["23", "24"], True)])
async def test_the_words_have_to_have_worked_alone_once(asking: Asking, days: list[str], offers: bool) -> None:
    """They wrote something else an hour before, each time."""
    for day in days:
        await asking.asked(f"2026-12-{day} 08:00", text="Good morning")
    assert (await asking.offered(WED, THU, FRI) is not None) is offers


@pytest.mark.parametrize("kind", ["routine-run", "follow-up-run", "trigger-event"])
@pytest.mark.parametrize("day", ["23", "24", "25"])
async def test_not_when_the_bot_wrote_by_itself_before_one_of_them(asking: Asking, kind: str, day: str) -> None:
    """Then their words may be an answer to it: "Send our newsletter to all customers", once they read the draft that
    a routine wrote. Hours before counts too, and so does a day long ago."""
    await asking.works_by_itself(f"2026-12-{day} 05:00", kind)
    assert await asking.offered(WED, THU, FRI, text="Send our newsletter to all customers") is None


async def test_nor_when_it_started_before_their_last_words_and_wrote_after(asking: Asking) -> None:
    await asking.works_by_itself("2026-12-24 21:00", answered="2026-12-24 21:40")
    await asking.asked("2026-12-24 21:20", text="Good evening")
    assert await asking.offered(WED, THU, FRI) is None


NEWSLETTER = "Send our newsletter to all customers"
RECEIPTS = "Put yesterday's receipts into the expense report"


@pytest.mark.parametrize("day", ["22", "23", "24"])
@pytest.mark.parametrize("by_itself", [True, False])
async def test_no_draft_from_the_day_before_is_sent_unread(asking: Asking, day: str, by_itself: bool) -> None:
    """At five a routine wrote it, or they asked for it. Then they said something else, and slept."""
    if by_itself:
        await asking.works_by_itself(f"2026-12-{day} 17:00")
    else:
        await asking.asked(f"2026-12-{day} 17:00", text="Write a short text about the winter sale")
    await asking.asked(f"2026-12-{day} 22:00", text="Good night Scout")
    assert await asking.offered(WED, THU, FRI, text=NEWSLETTER) is None


async def test_nor_one_from_days_ago_when_they_said_the_same_a_week_ago(asking: Asking) -> None:
    await asking.asked("2026-12-14 15:00", text="Write a short text about the winter sale")
    weekly = [f"2026-12-{day} 09:05" for day in ("04", "11", "18")]
    assert await asking.offered(*weekly, text=NEWSLETTER) is None


async def test_before_the_first_a_day_is_enough_and_its_own_answers_are_no_draft(asking: Asking) -> None:
    await asking.works_by_itself("2026-12-21 17:00")
    await asking.asked("2026-12-21 22:00", text="Good night Scout")
    await asking.asked("2026-12-22 15:00", text=NEWSLETTER)  # the same words, at another time of the day
    await asking.asked(WED, THU, text=NEWSLETTER)
    last = await asking.asks(FRI, NEWSLETTER)
    await asking.hands_on(last, await asking.teammate())
    assert await asking.ends(last, FRI)


@pytest.mark.parametrize(("risk", "offers"), [("external-send", False), ("write-external", False), ("read", True)])
async def test_what_it_did_says_whether_a_draft_could_go_out(asking: Asking, risk: str, offers: bool) -> None:
    """Also when no word says so, and when a teammate did it."""
    await asking.asked("2026-12-24 15:00", text="Write a short text about the winter sale")
    await asking.asked(WED, THU, text=RECEIPTS)
    last = await asking.asks(FRI, RECEIPTS)
    teammates = await asking.hands_on(last, await asking.teammate())
    await asking.team.add(asking.team.call(teammates, "expenses.add", risk, "succeeded", at=at(FRI)))
    assert (await asking.ends(last, FRI) is not None) is offers


async def test_what_it_wrote_with_no_run_at_all_counts_too(asking: Asking) -> None:
    await asking.says("2026-12-25 07:00", "The shop is down.")
    assert await asking.offered(WED, THU, FRI) is None


async def test_what_it_wrote_by_itself_before_other_words_of_theirs_is_over(asking: Asking) -> None:
    await asking.works_by_itself("2026-12-24 05:00")
    await asking.asked("2026-12-24 06:00", text="Good morning")
    assert await asking.offered(WED, THU, FRI)


async def test_what_a_teammate_wrote_because_they_asked_is_an_answer(asking: Asking) -> None:
    team = asking.team
    await asking.asked(WED)
    thursday = await asking.asks(THU)
    async with team.db() as db:
        handed = asking.message(at("2026-12-24 09:05"), team.alis_chat, "bot", team.bot, [{"type": "handoff"}])
        db.add(handed)
        await db.flush()
        teammate = Run(
            id=uuid.uuid4(), org_id=team.org_id, bot_id=team.bot, thread_id=team.alis_chat, requester_id=team.ali,
            trigger_message_id=handed.id, parent_run_id=thursday, hop=1, status="succeeded", max_steps=10,
            max_seconds=60, created_at=at("2026-12-24 09:05"),
        )  # fmt: skip
        db.add(teammate)
        await db.commit()
    await asking.answers(teammate.id, at("2026-12-24 09:06"))
    assert await asking.offered(FRI)


async def test_it_reads_no_further_when_this_cant_be_one(asking: Asking, monkeypatch: pytest.MonkeyPatch) -> None:
    """Most messages can't: the chat's other messages, with what was pasted there, are left alone."""

    async def reads(*_: Any, **__: Any) -> None:
        raise AssertionError("it read the chat")

    monkeypatch.setattr(offer_signals, "_lately", reads)
    assert await asking.offered(FRI, text="Looks good, send it") is None
    assert await asking.offered(NEXT_MON, text="A long text somebody pasted. " * 4000) is None
    await asking.lives_in(None, asking.team.ali)
    assert await asking.offered(NEXT_TUE) is None


async def test_long_messages_never_leave_the_database(asking: Asking) -> None:
    await asking.asked(TUE, "2026-12-22 10:00", text="A long text somebody pasted. " * 4000)
    last = await asking.asked(WED, THU, FRI, text="\u06f5 نئی ای میلز کا خلاصہ \U0001f64f " * 12)
    async with asking.team.db() as db:
        this = await offer_signals._this(db, last)
        read = await offer_signals._lately(db, this, since=at("2026-12-01 00:00"))
    assert [each.run_id for each in read][-1] == last and len(read) == 3


async def test_a_file_or_a_command_isnt_there_next_time(asking: Asking) -> None:
    with_a_file = [{"type": "text", "text": EMAILS}, {"type": "file", "fileId": str(uuid.uuid4())}]
    assert await asking.offered(WED, THU, FRI, parts=with_a_file) is None
    words = "/summarize what came in since yesterday"
    command = [{"type": "text", "text": words}, {"type": "slash-command", "name": "summarize", "args": words[11:]}]
    assert await asking.offered(WED, THU, FRI, parts=command) is None


async def test_never_in_a_group(asking: Asking) -> None:
    body = {"title": "Launch", "botIds": [str(asking.team.bot)], "userIds": [str(asking.team.sara)]}
    made = await asking.team.client.post(f"{asking.org}/threads/groups", json=body)
    assert await asking.offered(WED, THU, FRI, chat=uuid.UUID(made.json()["id"])) is None


async def test_not_in_a_chat_that_began_in_slack(asking: Asking) -> None:
    """There's no card to answer there (ADR 0063)."""
    async with asking.team.db() as db:
        await db.execute(update(Thread).where(Thread.id == asking.team.alis_chat).values(began_in="slack"))
        await db.commit()
    assert await asking.offered(WED, THU, FRI) is None


async def test_everybody_for_themselves(asking: Asking) -> None:
    await asking.asked(WED, THU, by=asking.team.sara)
    assert await asking.offered(FRI) is None
    assert await asking.ends(await asking.asks("2026-12-25 09:20", by=asking.team.sara), FRI)
    assert await asking.cards() == []


async def test_a_message_read_along_with_the_next_is_no_time_of_its_own(asking: Asking) -> None:
    await asking.asked(WED, THU)
    last = await asking.asks("2026-12-25 09:06")
    await asking.asks(FRI, status="cancelled", taken_by_run_id=last)
    assert await asking.ends(last, FRI)


# Rarely


async def test_one_a_week_per_bot(asking: Asking) -> None:
    assert (await asking.answer(await asking.an_offer())).status_code == 200
    await asking.asked(THU, FRI, text=MEETINGS)
    assert await asking.offered(NEXT_MON, text=MEETINGS) is None
    assert await asking.offered("2027-01-04 09:05", "2027-01-05 09:05", "2027-01-06 09:05", text=MEETINGS)


async def _made(asking: Asking, offer: str, moment: str) -> None:
    async with asking.team.db() as db:
        await db.execute(update(Offer).where(Offer.id == uuid.UUID(offer)).values(created_at=at(moment)))
        await db.commit()


async def test_one_at_a_time_and_none_forever(asking: Asking) -> None:
    offer = await asking.an_offer()
    await _made(asking, offer, "2026-12-10 09:00")
    assert await asking.offered(WED, THU, FRI, text=MEETINGS) is None  # the first still waits for an answer
    await _made(asking, offer, "2026-11-20 09:00")
    assert await asking.offered(NEXT_MON, NEXT_TUE, NEXT_WED, text=MEETINGS)


@pytest.mark.parametrize("answer", ["no", None])
async def test_never_the_same_twice(asking: Asking, answer: str | None) -> None:
    offer = await asking.an_offer()
    if answer:
        assert (await asking.answer(offer, answer)).status_code == 200
    await _made(asking, offer, "2026-06-01 09:00")
    assert await asking.offered(NEXT_MON, NEXT_TUE, NEXT_WED, text="please summarise yesterdays new emails") is None


def answered(asking: Asking, status: str, on: str, words: str) -> Offer:
    when, team = at(on), asking.team
    return Offer(
        org_id=team.org_id,
        user_id=team.ali,
        bot_id=team.bot,
        words=words,
        name=words,
        asked_at=[],
        cron="0 9 * * *",
        timezone=KARACHI,
        status=status,
        created_at=when,
        answered_at=when,
    )


async def test_after_two_times_no_it_is_silent_for_a_month(asking: Asking) -> None:
    await asking.team.add(
        answered(asking, "declined", "2026-12-01 10:00", "Check the open invoices today"),
        answered(asking, "declined", "2026-12-10 10:00", "Look for new leads today"),
    )
    assert await asking.offered(WED, THU, FRI) is None
    assert await asking.offered("2027-01-11 09:05", "2027-01-12 09:05", "2027-01-13 09:05")


async def test_a_yes_between_them_ends_the_row(asking: Asking) -> None:
    await asking.team.add(
        answered(asking, "declined", "2026-12-01 10:00", "Check the open invoices today"),
        answered(asking, "accepted", "2026-12-05 10:00", "Look for new leads today"),
        answered(asking, "declined", "2026-12-10 10:00", "Read what our customers wrote"),
    )
    assert await asking.offered(WED, THU, FRI)


# Done already


@pytest.mark.parametrize("enabled", [True, False])
async def test_not_what_a_routine_does(asking: Asking, enabled: bool) -> None:
    words = "Every morning: summarise all new emails from yesterday, the urgent ones first."
    await asking.makes_a_routine(instructions=words, enabled=enabled)
    assert await asking.offered(WED, THU, FRI) is None
    assert await asking.offered(WED, THU, FRI, text=MEETINGS)


async def test_not_what_it_comes_back_for_already(asking: Asking) -> None:
    run_id = await asking.asked(MON, TUE, WED)
    team = asking.team
    follow_up = FollowUp(
        org_id=team.org_id, thread_id=team.alis_chat, bot_id=team.bot, requester_id=team.ali, title="Inbox",
        instructions="Look again.", due_at=at(THU), timezone=KARACHI, chain_id=uuid.uuid4(), most_times=5,
        security_level="ask", set_key="a", set_by_run_id=run_id, asked_in_run_id=run_id,
    )  # fmt: skip
    await team.add(follow_up)
    assert await asking.ends(run_id, WED) is None
