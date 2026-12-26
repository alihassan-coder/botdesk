"""Answering an offer (ADR 0065). A yes makes an ordinary routine through `routine_service`, as the person who asked and
with every check there is: from then on nothing about it is special. The chat's event lock is taken first, then the
offer's row, so two presses at once are one after the other."""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.errors import BadRequest, Conflict
from src.models import Bot, Offer, Routine
from src.runtime.same_request import mostly_in
from src.schemas.routine import RoutineIn
from src.services import routine_service
from src.services.run_event_service import add_event, lock_chat

OFFER_UPDATED = "offer_updated"
SAID_YES = "You already said yes to this. Its routine is under Routines."
OTHER_BOT = "This offer is about another bot."
THERE_ALREADY = "offer_done_already"  # the error's code
DONE_ALREADY = "You already have a routine for this: \u201c{name}\u201d. Nothing new was made."
SWITCHED_OFF = "You already have a routine for this, \u201c{name}\u201d, but it's off. Switch it on under Routines."


async def accept(db: AsyncSession, offer: Offer, *, changed: RoutineIn | None, now: datetime) -> None:
    """The yes: a routine, as they changed it or as the card said. Also after a no. Pressed twice, it's one routine.
    The caller commits, and announces the chat."""
    await _lock(db, offer)
    if offer.status == "accepted":
        return
    data = changed or RoutineIn(
        bot_id=offer.bot_id, name=offer.name, instructions=offer.words, cron=offer.cron, timezone=offer.timezone
    )
    if data.bot_id != offer.bot_id:
        raise BadRequest(OTHER_BOT)
    await _refuse_a_second(db, offer, data.instructions)
    routine = await routine_service.create_routine(db, org_id=offer.org_id, user_id=offer.user_id, data=data, now=now)
    await routine_service.announce_created(db, routine)
    offer.status, offer.answered_at, offer.routine_id = "accepted", now, routine.id
    _tell(db, offer)


async def decline(db: AsyncSession, offer: Offer, *, now: datetime) -> None:
    await _lock(db, offer)
    if offer.status == "accepted":
        raise Conflict(SAID_YES)
    if offer.status == "open":
        offer.status, offer.answered_at = "declined", now
        _tell(db, offer)


async def _refuse_a_second(db: AsyncSession, offer: Offer, instructions: str) -> None:
    """They may have made it by hand between the offer and the yes, in words of their own. In quite other words nobody
    sees that but them: the card names the routines they have with this bot."""
    bot = await db.get_one(Bot, offer.bot_id)
    called = (bot.name, bot.handle)
    theirs = await db.scalars(
        select(Routine).where(Routine.created_by == offer.user_id, Routine.bot_id == offer.bot_id)
    )
    for routine in theirs:
        if mostly_in(instructions, f"{routine.name}\n{routine.instructions}", called=called):
            why = DONE_ALREADY if routine.enabled else SWITCHED_OFF
            raise Conflict(why.format(name=routine.name), code=THERE_ALREADY)


async def _lock(db: AsyncSession, offer: Offer) -> None:
    if offer.thread_id is not None:
        await lock_chat(db, offer.thread_id)
    await db.refresh(offer, with_for_update=True)


def _tell(db: AsyncSession, offer: Offer) -> None:
    """Whoever has the chat open, on the phone too, asks again how it stands."""
    if offer.thread_id is None:
        return
    data = {"offerId": str(offer.id), "botId": str(offer.bot_id)}
    add_event(db, org_id=offer.org_id, thread_id=offer.thread_id, run_id=None, kind=OFFER_UPDATED, data=data)
