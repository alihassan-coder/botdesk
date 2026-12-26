"""Handles offers (ADR 0065): the card on which a bot asks whether to do by itself what someone keeps asking for."""

import uuid
from collections.abc import Sequence
from dataclasses import asdict

from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import Access
from src.core.database import utcnow
from src.core.secrets import SecretBox
from src.models import Offer
from src.runtime.runner import RunManager
from src.schemas.offer import OfferAnswerIn, OfferBase, OfferOut
from src.services import offer_answers, offer_facts, offer_service, org_plugins


async def in_chat(
    db: AsyncSession, access: Access, runs: RunManager, secrets: SecretBox, thread_id: uuid.UUID
) -> list[OfferOut]:
    offers = await offer_service.in_chat(db, org_id=access.org.id, user_id=access.user.id, thread_id=thread_id)
    return await _shown(db, access, runs, secrets, offers)


async def answer(
    db: AsyncSession, access: Access, runs: RunManager, secrets: SecretBox, offer_id: uuid.UUID, body: OfferAnswerIn
) -> OfferOut:
    offer = await offer_service.get_for(db, org_id=access.org.id, user_id=access.user.id, offer_id=offer_id)
    if body.answer == "yes":
        await offer_answers.accept(db, offer, changed=body.routine, now=utcnow())
    else:
        await offer_answers.decline(db, offer, now=utcnow())
    await db.commit()
    if offer.thread_id is not None:
        runs.bus.announce(offer.thread_id)
    (shown,) = await _shown(db, access, runs, secrets, [offer])
    return shown


async def _shown(
    db: AsyncSession, access: Access, runs: RunManager, secrets: SecretBox, offers: Sequence[Offer]
) -> list[OfferOut]:
    """Each with what's true of its bot now: one bot, in one chat."""
    bots = {offer.bot_id for offer in offers}
    # The organization's MCP servers too, so their tools get their titles.
    registry = await org_plugins.org_registry(db, runs.registry, access.org.id, runs.mcp) if bots else runs.registry
    known = {
        bot_id: await offer_facts.facts(
            db, access.org, bot_id, access.user.id, registry=registry, settings=runs.settings, secrets=secrets
        )
        for bot_id in bots
    }
    return [OfferOut(**OfferBase.model_validate(offer).model_dump(), **asdict(known[offer.bot_id])) for offer in offers]
