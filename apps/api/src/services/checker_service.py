"""Who may read an organization's work to check it (ADR 0041 §2). BotDesk asks once, naming the company;
an owner or admin answers here, one company at a time, and can change it any time."""

import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.errors import BadRequest
from src.models import Organization
from src.runtime.checking.choose import CheckerChoice, Offer, is_reader, reader_name, readers_offered
from src.schemas.organization import CheckerOut, CheckersOut


def checkers_out(allowed: Sequence[str] | None, offers: Sequence[Offer]) -> CheckersOut:
    """Everyone the connected providers could have check. One that was said yes to stays listed when its
    key is gone: the yes would count again with the next key, so people must be able to take it back."""
    offered = readers_offered(offers)
    known = {choice.reader for choice in offered}
    checkers = [_offered(choice, choice.reader in (allowed or ())) for choice in offered]
    checkers += [_gone(reader) for reader in allowed or () if reader not in known and is_reader(reader)]
    return CheckersOut(answered=allowed is not None, checkers=checkers)


def _offered(choice: CheckerChoice, allowed: bool) -> CheckerOut:
    return CheckerOut(
        reader=choice.reader, name=choice.name, model=choice.model, company=choice.reader_name, allowed=allowed
    )


def _gone(reader: str) -> CheckerOut:
    return CheckerOut(reader=reader, name=None, model=None, company=reader_name(reader), allowed=True)


async def answer(db: AsyncSession, org_id: uuid.UUID, reader: str, *, allowed: bool) -> list[str]:
    """Say yes or no to one company. The row is locked, so two admins answering at once both count.
    Doesn't commit."""
    if not is_reader(reader):
        raise BadRequest("BotDesk doesn't know that AI company.")
    org = (await db.execute(select(Organization).where(Organization.id == org_id).with_for_update())).scalar_one()
    await db.refresh(org, ["checker_companies"])
    others = [known for known in org.checker_companies or () if known != reader]
    org.checker_companies = [*others, reader] if allowed else others
    return org.checker_companies
