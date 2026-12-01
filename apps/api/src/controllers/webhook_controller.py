"""Handles webhook triggers (ADR 0027): a bot's webhooks (owners and admins change them, everyone sees
them) and the public door events come in by. The rules are in webhook_service."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import Access
from src.core.config import Settings
from src.core.errors import NotFound, TooManyRequests
from src.core.rate_limit import Limit, RateLimiter
from src.runtime.runner import RunManager
from src.schemas.webhook import WebhookCreatedOut, WebhookIn, WebhookOut, WebhookUpdate
from src.services import bot_service, webhook_service

TOO_MANY = "This webhook is getting too many events. Try again in a minute."
TOO_MANY_TRIES = "Too many webhook calls from this address. Try again in a minute."
# Calls from one address, to any webhook or none: guessing costs, before any lookup.
PER_ADDRESS_PER_MINUTE = 120
NO_SUCH_WEBHOOK = "There's no webhook at this address."


async def list_webhooks(db: AsyncSession, access: Access, bot_id: uuid.UUID) -> list[WebhookOut]:
    bot = await bot_service.get_bot(db, access.org.id, bot_id)
    return [webhook_service.webhook_out(w) for w in await webhook_service.of_bot(db, bot.id)]


async def create_webhook(
    db: AsyncSession, access: Access, bot_id: uuid.UUID, body: WebhookIn, settings: Settings
) -> WebhookCreatedOut:
    access.require_admin()
    bot = await bot_service.get_bot(db, access.org.id, bot_id)
    webhook, secret = await webhook_service.create(
        db, bot, created_by=access.user.id, name=body.name, instructions=body.instructions
    )
    await db.commit()
    await db.refresh(webhook)
    return webhook_service.created_out(webhook, settings, secret)


async def update_webhook(
    db: AsyncSession, access: Access, bot_id: uuid.UUID, webhook_id: uuid.UUID, body: WebhookUpdate
) -> WebhookOut:
    access.require_admin()
    webhook = await webhook_service.get(db, await bot_service.get_bot(db, access.org.id, bot_id), webhook_id)
    for field, value in body.model_dump(exclude_none=True).items():
        setattr(webhook, field, value.strip() if isinstance(value, str) else value)
    await db.commit()
    await db.refresh(webhook)
    return webhook_service.webhook_out(webhook)


async def new_url(
    db: AsyncSession, access: Access, bot_id: uuid.UUID, webhook_id: uuid.UUID, settings: Settings
) -> WebhookCreatedOut:
    access.require_admin()
    webhook = await webhook_service.get(db, await bot_service.get_bot(db, access.org.id, bot_id), webhook_id)
    secret = webhook_service.new_url(webhook)
    await db.commit()
    await db.refresh(webhook)
    return webhook_service.created_out(webhook, settings, secret)


async def remove_webhook(db: AsyncSession, access: Access, bot_id: uuid.UUID, webhook_id: uuid.UUID) -> None:
    access.require_admin()
    webhook = await webhook_service.get(db, await bot_service.get_bot(db, access.org.id, bot_id), webhook_id)
    await webhook_service.remove(db, webhook)
    await db.commit()


async def receive_event(
    db: AsyncSession, runs: RunManager, limiter: RateLimiter, secret: str, body: bytes, settings: Settings
) -> None:
    """An app posted an event: its message and tainted run are saved together, then the run starts."""
    webhook = await webhook_service.find(db, secret)
    if webhook is None:
        raise NotFound(NO_SUCH_WEBHOOK)
    if (wait := limiter.hit((f"webhook:{webhook.id}", Limit(webhook_service.PER_MINUTE, 60)))) is not None:
        raise TooManyRequests(TOO_MANY, retry_after_seconds=wait)
    thread, run = await webhook_service.receive(db, webhook, webhook_service.payload_of(body), settings=settings)
    await runs.start(db, [run])
    await db.commit()
    runs.bus.announce(thread.id)
