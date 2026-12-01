"""Webhook triggers (ADR 0027): a bot's secret URL that any app can post events to.

Owners and admins add, change and remove a bot's webhooks; everyone in the organization sees them,
never their secrets. An event (`receive`) works like a Gmail trigger's (trigger_service.record): in
the bot's DM with whoever added the webhook, a system message with a `trigger-event` part, and a
queued run that acts for them and starts tainted (the body came from outside). The webhook's own
instructions go in the part, so the run reads them outside the untrusted block. Callers commit.
"""

import hashlib
import json
import secrets
import uuid
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import Settings
from src.core.database import utcnow
from src.core.errors import NotFound
from src.models import Bot, Membership, Run, Thread, Webhook
from src.schemas.webhook import WebhookCreatedOut, WebhookOut
from src.services import run_service, thread_service
from src.services.trigger_service import save_event_message, system_message

MAX_BODY_BYTES = 64 * 1024
PER_MINUTE = 30
PLUGIN_ID = "webhook"
NOT_FOUND = "That webhook isn't on this bot."


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def _new_secret() -> tuple[str, str, str]:
    """(secret, its hash, its last 4 characters)."""
    secret = secrets.token_urlsafe(32)
    return secret, _hash(secret), secret[-4:]


def url_for(settings: Settings, secret: str) -> str:
    return f"{settings.api_public_url.rstrip('/')}/api/v1/hooks/{secret}"


def webhook_out(webhook: Webhook) -> WebhookOut:
    return WebhookOut.model_validate(webhook)


def created_out(webhook: Webhook, settings: Settings, secret: str) -> WebhookCreatedOut:
    return WebhookCreatedOut(**webhook_out(webhook).model_dump(), url=url_for(settings, secret))


async def of_bot(db: AsyncSession, bot_id: uuid.UUID) -> list[Webhook]:
    return list(await db.scalars(select(Webhook).where(Webhook.bot_id == bot_id).order_by(Webhook.created_at)))


async def get(db: AsyncSession, bot: Bot, webhook_id: uuid.UUID) -> Webhook:
    webhook = await db.get(Webhook, webhook_id)
    if webhook is None or webhook.bot_id != bot.id:
        raise NotFound(NOT_FOUND)
    return webhook


async def create(
    db: AsyncSession, bot: Bot, *, created_by: uuid.UUID, name: str, instructions: str
) -> tuple[Webhook, str]:
    """A new webhook and its secret (kept only as a hash: the caller shows the URL once)."""
    secret, secret_hash, hint = _new_secret()
    webhook = Webhook(
        org_id=bot.org_id,
        bot_id=bot.id,
        created_by=created_by,
        name=name,
        instructions=instructions,
        secret_hash=secret_hash,
        secret_hint=hint,
    )
    db.add(webhook)
    await db.flush()
    return webhook, secret


def new_url(webhook: Webhook) -> str:
    """A new secret: the old URL stops working at once."""
    secret, webhook.secret_hash, webhook.secret_hint = _new_secret()
    return secret


async def remove(db: AsyncSession, webhook: Webhook) -> None:
    await db.delete(webhook)
    await db.flush()


# An event


async def find(db: AsyncSession, secret: str) -> Webhook | None:
    """The switched-on webhook with this secret, while its adder is still in the organization."""
    if not secret or len(secret) > 100:
        return None
    webhook = await db.scalar(select(Webhook).where(Webhook.secret_hash == _hash(secret), Webhook.enabled))
    if webhook is None:
        return None
    member = await db.scalar(
        select(Membership.user_id).where(Membership.org_id == webhook.org_id, Membership.user_id == webhook.created_by)
    )
    return webhook if member is not None else None


def payload_of(body: bytes) -> Any:
    """The body as JSON when it is JSON, else as text. Never a NUL character (Postgres can't keep one),
    and JSON nested too deep to read back is kept as text."""
    text = body.decode("utf-8", errors="replace").replace("\x00", "")
    if not text.strip():
        return {}
    try:
        payload = _without_nul(json.loads(text))
        json.dumps(payload)  # as the run will read it
    except (ValueError, RecursionError):
        return {"text": text}
    return payload


def _without_nul(value: Any) -> Any:
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, list):
        return [_without_nul(item) for item in value]
    if isinstance(value, dict):
        return {_without_nul(key): _without_nul(item) for key, item in value.items()}
    return value


async def receive(db: AsyncSession, webhook: Webhook, payload: Any, *, settings: Settings) -> tuple[Thread, Run]:
    """The event's message and tainted run, in the bot's DM with whoever added the webhook."""
    thread = await thread_service.open_dm(db, org_id=webhook.org_id, user_id=webhook.created_by, bot_id=webhook.bot_id)
    part: dict[str, Any] = {
        "type": run_service.TRIGGER_EVENT_PART,
        "pluginId": PLUGIN_ID,
        "trigger": str(webhook.id),
        "title": webhook.name,
        "externalId": str(uuid.uuid4()),
        "payload": payload,
        "instructions": webhook.instructions,
    }
    message = system_message(db, thread, [thread_service.text_part(f"{webhook.name} received an event"), part])
    await db.flush()
    run = run_service.queued_run(
        thread, bot_id=webhook.bot_id, trigger=message, settings=settings, requester_id=webhook.created_by
    )
    run.tainted = True  # the body came from outside (ADR 0027 §2)
    db.add(run)
    await db.flush()
    await save_event_message(db, message, thread, run.id)
    await db.execute(
        update(Webhook).where(Webhook.id == webhook.id).values(received=Webhook.received + 1, last_received_at=utcnow())
    )
    return thread, run
