"""Handles offers (ADR 0065): the card on which a bot asks whether to do by itself what someone keeps asking for."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import Access
from src.core.database import utcnow
from src.runtime.runner import RunManager
from src.schemas.offer import OfferAnswerIn, OfferOut
from src.services import offer_answers, offer_service


async def in_chat(db: AsyncSession, access: Access, thread_id: uuid.UUID) -> list[OfferOut]:
    offers = await offer_service.in_chat(db, org_id=access.org.id, user_id=access.user.id, thread_id=thread_id)
    return [OfferOut.model_validate(offer) for offer in offers]


async def answer(
    db: AsyncSession, access: Access, runs: RunManager, offer_id: uuid.UUID, body: OfferAnswerIn
) -> OfferOut:
    offer = await offer_service.get_for(db, org_id=access.org.id, user_id=access.user.id, offer_id=offer_id)
    if body.answer == "yes":
        await offer_answers.accept(db, offer, changed=body.routine, now=utcnow())
    else:
        await offer_answers.decline(db, offer, now=utcnow())
    await db.commit()
    if offer.thread_id is not None:
        runs.bus.announce(offer.thread_id)
    return OfferOut.model_validate(offer)
