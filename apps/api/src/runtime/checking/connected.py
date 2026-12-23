"""Checkers from the providers a run can reach (its requester's own keys first, then the organization's,
then the server's), and the bookkeeping of what they cost: a check is its own line in usage."""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable, Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.config import Settings
from src.core.secrets import SecretBox
from src.models import Organization, UsageRecord
from src.runtime.chat_model import ModelPrice, cache_tokens
from src.runtime.checking.checker import Tokens
from src.runtime.checking.choose import Chosen, Offer, choose_checkers
from src.services import pricing, provider_service, usage_service
from src.services.model_catalog import ModelCatalog
from src.services.provider_service import ProviderAccess

logger = logging.getLogger(__name__)

LIST_SECONDS = 4.0  # a provider's model list is cached; a slow one isn't worth holding a reply for
CHECK_USAGE = "check"  # `usage_records.kind`

MAX_CALLS = 5  # a run's checks and second opinions together: they're on somebody's bill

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

    async def _offer(self, org_id: uuid.UUID, access: ProviderAccess) -> Offer:
        models = None
        if self._catalog is not None:
            try:
                async with asyncio.timeout(LIST_SECONDS):
                    models = {info.model: info.name for info in await self._catalog.models(org_id, access)}
            except Exception as error:  # the list is a help, not a must
                logger.info("Couldn't list %s's models for a check: %s", access.provider_id, type(error).__name__)
        return Offer(access.provider_id, access.kind, models)


async def calls_so_far(db: AsyncSession, run_id: uuid.UUID) -> int:
    query = select(func.count()).where(UsageRecord.run_id == run_id, UsageRecord.kind == CHECK_USAGE)
    return await db.scalar(query) or 0


async def record_check(
    db: AsyncSession, *, org_id: uuid.UUID, bot_id: uuid.UUID, run_id: uuid.UUID, price: ModelPrice, tokens: Tokens
) -> None:
    """What one check used, as its own kind of usage. Commits."""
    read, written = cache_tokens(tokens.usage)
    usage_service.record(
        db,
        org_id=org_id,
        bot_id=bot_id,
        run_id=run_id,
        kind=CHECK_USAGE,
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
    await db.commit()
