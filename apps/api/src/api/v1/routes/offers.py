import uuid
from typing import Annotated

from fastapi import APIRouter, Query

from src.api.deps import Db, OrgAccess, Runs
from src.controllers import offer_controller
from src.schemas.offer import OfferAnswerIn, OfferOut

router = APIRouter(prefix="/orgs/{org_id}/offers", tags=["offers"])


@router.get("")
async def list_offers(
    access: OrgAccess, db: Db, thread_id: Annotated[uuid.UUID, Query(alias="threadId")]
) -> list[OfferOut]:
    """What the bot of this chat offered you to do by itself, the newest first (at most 50). 404 unless you're in the
    chat."""
    return await offer_controller.in_chat(db, access, thread_id)


@router.post("/{offer_id}/answer")
async def answer(offer_id: uuid.UUID, body: OfferAnswerIn, access: OrgAccess, db: Db, runs: Runs) -> OfferOut:
    """`yes` makes a routine of yours, as `POST /routines` does; only you can answer (404 for anyone else). 409
    `offer_done_already` when you made the same routine yourself meanwhile."""
    return await offer_controller.answer(db, access, runs, offer_id, body)
