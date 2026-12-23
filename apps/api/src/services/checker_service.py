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


def checkers_out(allowed: Sequence[str] | None, offers: Sequence[Offer], members: Sequence[Offer] = ()) -> CheckersOut:
    """Everyone who could check a run's work here: with the keys every run may use (`offers`), and with those
    members added for themselves (`members`). One that was said yes to stays listed when its key is gone:
    the yes would count again with the next key, so people must be able to take it back."""
    yes = allowed or ()
    checkers = {choice.reader: _offered(choice, choice.reader in yes) for choice in readers_offered(offers)}
    for choice in readers_offered(members):
        checkers.setdefault(choice.reader, _on_members_keys(choice, choice.reader in yes))
    for reader in yes:
        if is_reader(reader):
            checkers.setdefault(reader, _gone(reader))
    return CheckersOut(answered=allowed is not None, checkers=list(checkers.values()))


def _offered(choice: CheckerChoice, allowed: bool) -> CheckerOut:
    return CheckerOut(
        reader=choice.reader, name=choice.name, model=choice.model, company=choice.reader_name, allowed=allowed
    )


def _on_members_keys(choice: CheckerChoice, allowed: bool) -> CheckerOut:
    return CheckerOut(
        reader=choice.reader,
        name=choice.name,
        model=None,
        company=choice.reader_name,
        allowed=allowed,
        on_members_keys=True,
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
