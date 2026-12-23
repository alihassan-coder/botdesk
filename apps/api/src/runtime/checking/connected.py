"""Checkers from the providers a run can reach (its requester's own keys first, then the organization's,
then the server's), and the bookkeeping of what they cost: a check is its own line in usage."""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable, Sequence
from typing import TYPE_CHECKING, NamedTuple

from langchain_core.language_models import BaseChatModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.config import Settings
from src.core.database import utcnow
from src.core.secrets import SecretBox
from src.models import Organization, UsageRecord
from src.runtime.chat_model import ModelPrice, ModelUnavailable, cache_tokens
from src.runtime.checking.checker import CheckFailed, Spent, Tokens
from src.runtime.checking.choose import CheckerChoice, Chosen, Offer, choose_checkers
from src.services import pricing, provider_service, usage_service
from src.services.model_catalog import ModelCatalog
from src.services.provider_service import ProviderAccess

if TYPE_CHECKING:  # the graph imports this file
    from src.runtime.graph.deps import RunDeps

logger = logging.getLogger(__name__)

LIST_SECONDS = 4.0  # a provider's model list is cached; a slow one isn't worth holding a reply for
CHECK_USAGE = "check"  # `usage_records.kind`
OPINION_USAGE = "second_opinion"
# Calls per run, both kinds together. Second opinions come first and take 3 at most, so the answer keeps its check
# and the look after a correction.
MOST_CALLS = 5
MOST_OPINIONS = 3

# (organization, the model that did the work, whether it did all of it, the run's requester) → who may check it.
CheckersFor = Callable[[uuid.UUID, str, bool, uuid.UUID | None], Awaitable[Chosen]]


class ConnectedCheckers:
    def __init__(
        self,
        settings: Settings,
        sessionmaker: async_sessionmaker[AsyncSession],
        secrets: SecretBox,
        catalog: ModelCatalog | None,
    ) -> None:
        self._settings = settings
        self._sessionmaker = sessionmaker
        self._secrets = secrets
        self._catalog = catalog

    async def __call__(
        self, org_id: uuid.UUID, worker_model_id: str, did_it_all: bool, requester_id: uuid.UUID | None
    ) -> Chosen:
        async with self._sessionmaker() as db:
            allowed = await db.scalar(select(Organization.checker_companies).where(Organization.id == org_id))
        offers = await self.offers(org_id, requester_id)
        worker = worker_model_id or self._settings.default_model_id
        return choose_checkers(worker, offers, allowed, did_it_all=did_it_all)

    async def offers(self, org_id: uuid.UUID, member_id: uuid.UUID | None) -> Sequence[Offer]:
        """What the connected providers offer now, as a run of this member would reach them."""
        async with self._sessionmaker() as db:
            connected, _ = await provider_service.connections(
                db, org_id, self._settings, self._secrets, member_id=member_id
            )
        return await asyncio.gather(*(self._offer(org_id, access) for access in connected if access.kind != "custom"))

    async def brought_by_members(self, org_id: uuid.UUID) -> Sequence[Offer]:
        """Providers members added their own key for: they check those members' work only. Without their models,
        since listing those would use someone's key for somebody else."""
        async with self._sessionmaker() as db:
            return [Offer(kind, kind) for kind in await provider_service.members_providers(db, org_id)]

    async def _offer(self, org_id: uuid.UUID, access: ProviderAccess) -> Offer:
        models = None
        if self._catalog is not None:
            try:
                async with asyncio.timeout(LIST_SECONDS):
                    models = {info.model: info.name for info in await self._catalog.models(org_id, access)}
            except Exception as error:  # the list is a help, not a must
                logger.info("Couldn't list %s's models for a check: %s", access.provider_id, type(error).__name__)
        return Offer(access.provider_id, access.kind, models)


class Ready(NamedTuple):
    model: BaseChatModel
    spent: Spent  # to be told what the call used


async def ready_to_ask(deps: "RunDeps", choice: CheckerChoice, *, kind: str, chars: int) -> Ready:
    """The checker's model, when the run may still ask: `MOST_CALLS` per run, within the bot's and the
    organization's budgets (the check is on their bill). Raises `CheckFailed`."""
    async with deps.sessionmaker() as db:
        calls = select(UsageRecord.kind).where(UsageRecord.run_id == deps.run_id)
        asked = list(await db.scalars(calls.where(UsageRecord.kind.in_((CHECK_USAGE, OPINION_USAGE)))))
    if len(asked) >= MOST_CALLS or (kind == OPINION_USAGE and asked.count(kind) >= MOST_OPINIONS):
        raise CheckFailed("this task had its share of checks")
    try:
        model = await deps.model_for(choice.model_id)
    except ModelUnavailable as error:
        raise CheckFailed("its key doesn't work", unreached=True) from error
    price = await deps.price_for(choice.model_id)
    async with deps.sessionmaker() as db:
        stop = await usage_service.budget_stop(
            db,
            org_id=deps.org_id,
            bot_id=deps.bot_id,
            estimate_usd=pricing.estimate_usd(price.pricing, chars),
            now=utcnow(),
        )
    if stop:
        raise CheckFailed("this month's budget is used up")

    async def spent(tokens: Tokens) -> None:
        async def save() -> None:
            async with deps.sessionmaker() as db:
                _record(db, deps, kind, price, tokens)
                await db.commit()

        await deps.unstoppable(save())

    return Ready(model, spent)


def _record(db: AsyncSession, deps: "RunDeps", kind: str, price: ModelPrice, tokens: Tokens) -> None:
    read, written = cache_tokens(tokens.usage)
    usage_service.record(
        db,
        org_id=deps.org_id,
        bot_id=deps.bot_id,
        run_id=deps.run_id,
        kind=kind,
        provider=price.provider,
        model_id=price.model_id,
        input_tokens=tokens.input_tokens,
        output_tokens=tokens.output_tokens,
        cache_read_tokens=read,
        cache_write_tokens=written,
        cost_usd=pricing.cost_usd(
            price.pricing,
            tokens.input_tokens,
            tokens.output_tokens,
            cache_read_tokens=read,
            cache_write_tokens=written,
        ),
        estimated=tokens.estimated,
    )
