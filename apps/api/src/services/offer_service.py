"""Offers (ADR 0065): a bot asks whether to do by itself what a person keeps asking it for at the same time.

`offer_signals` sees the habit; here BotDesk decides whether to speak of it, which is rarely: no request twice, one
offer a week and one waiting for an answer per person and bot, nothing that's done already, and after two times "no" in
a row none at all for a while. The card is a system message in the person's own chat with the bot, and only they see
it and answer it (`offer_answers`)."""

import uuid
from collections.abc import Sequence
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import as_utc
from src.core.errors import NotFound
from src.models import FollowUp, Message, Offer, Routine, Thread
from src.runtime.same_request import mostly_in, same_request, short_name
from src.services import thread_service
from src.services.offer_signals import Habit
from src.services.run_event_service import add_event, lock_chat

OFFER_PART = "offer"
ONE_IN = timedelta(days=7)  # per person and bot
WAITS_FOR = timedelta(days=30)  # an offer nobody answered: so long the bot makes no other
TIMES_NO = 2  # in a row, to any of the organization's bots
SILENT_FOR = timedelta(days=30)
SHOWN_IN_CHAT = 50

NOT_FOUND = "This offer isn't there any more: its bot or its chat was removed."


# Asking


async def offer(db: AsyncSession, habit: Habit, *, now: datetime) -> Offer | None:
    """Ask on a card in the chat, unless there's a reason not to. The caller commits, and announces the chat."""
    if not await _may_ask(db, habit, now) or await _is_taken_care_of(db, habit):
        return None
    thread = await db.get(Thread, habit.thread_id)
    if thread is None or not await thread_service.can_follow(db, thread.id, habit.person_id):
        return None  # they left while it worked
    await lock_chat(db, thread.id)
    made = Offer(
        org_id=habit.org_id,
        user_id=habit.person_id,
        bot_id=habit.bot_id,
        thread_id=thread.id,
        words=habit.words,
        name=short_name(habit.words, called=habit.called),
        asked_at=[at.isoformat() for at in habit.times],
        cron=habit.cron,
        timezone=habit.timezone,
    )
    db.add(made)
    await db.flush()
    message = Message(
        org_id=thread.org_id,
        thread_id=thread.id,
        author_type="system",
        author_id=None,  # so no bot reads it as something said in the chat
        parts=[
            thread_service.text_part(f"Should I do this by myself from now on? {made.name}"),
            {"type": OFFER_PART, "offerId": str(made.id)},
        ],
        status="complete",
    )
    db.add(message)
    await db.flush()
    thread.last_message_at = message.created_at
    out = thread_service.message_out(message).model_dump(mode="json", by_alias=True)
    add_event(db, org_id=thread.org_id, thread_id=thread.id, run_id=None, kind="message_saved", data={"message": out})
    return made


async def _may_ask(db: AsyncSession, habit: Habit, now: datetime) -> bool:
    rows = await db.scalars(select(Offer).where(Offer.user_id == habit.person_id, Offer.org_id == habit.org_id))
    offers = list(rows)
    for each in offers:
        if each.bot_id != habit.bot_id:
            continue
        since = now - as_utc(each.created_at)
        if since < ONE_IN or (each.status == "open" and since < WAITS_FOR):
            return False
        if same_request(each.words, habit.words, called=habit.called):
            return False
    return not _said_no_lately(offers, now)


def _said_no_lately(offers: Sequence[Offer], now: datetime) -> bool:
    """The last times they answered it was no: they don't want to be asked."""
    answered = [(as_utc(each.answered_at), each.status) for each in offers if each.answered_at is not None]
    last = sorted(answered, reverse=True)[:TIMES_NO]
    return len(last) == TIMES_NO and all(status == "declined" for _, status in last) and now - last[0][0] < SILENT_FOR


async def _is_taken_care_of(db: AsyncSession, habit: Habit) -> bool:
    """A routine of theirs with this bot does it, on or off, or the bot comes back for it by itself."""
    routines = await db.execute(
        select(Routine.name, Routine.instructions).where(
            Routine.created_by == habit.person_id, Routine.bot_id == habit.bot_id
        )
    )
    waiting = await db.execute(
        select(FollowUp.title, FollowUp.instructions, FollowUp.set_by_run_id, FollowUp.asked_in_run_id).where(
            FollowUp.requester_id == habit.person_id, FollowUp.bot_id == habit.bot_id, FollowUp.status == "waiting"
        )
    )
    follow_ups = waiting.all()
    if any({row.set_by_run_id, row.asked_in_run_id} & habit.run_ids for row in follow_ups):
        return True
    texts = [f"{title}\n{instructions}" for title, instructions, *_ in [*routines.all(), *follow_ups]]
    return any(mostly_in(habit.words, text, called=habit.called) for text in texts)


# Reading


async def get_for(db: AsyncSession, *, org_id: uuid.UUID, user_id: uuid.UUID, offer_id: uuid.UUID) -> Offer:
    offer = await db.get(Offer, offer_id)
    if offer is None or offer.org_id != org_id or offer.user_id != user_id:
        raise NotFound(NOT_FOUND)
    return offer


async def in_chat(db: AsyncSession, *, org_id: uuid.UUID, user_id: uuid.UUID, thread_id: uuid.UUID) -> list[Offer]:
    """What the chat's cards show, the newest first. 404 for someone who isn't in it."""
    await thread_service.get_thread(db, org_id=org_id, user_id=user_id, thread_id=thread_id)
    rows = await db.scalars(
        select(Offer)
        .where(Offer.thread_id == thread_id, Offer.user_id == user_id)
        .order_by(Offer.created_at.desc(), Offer.id)
        .limit(SHOWN_IN_CHAT)
    )
    return list(rows)


async def member_left(db: AsyncSession, *, org_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """What they were asked goes with them."""
    await db.execute(delete(Offer).where(Offer.org_id == org_id, Offer.user_id == user_id))
