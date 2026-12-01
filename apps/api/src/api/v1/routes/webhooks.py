import uuid

from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse

from src.api.deps import AppSettings, ClientIp, Db, OrgAccess, Runs
from src.controllers import webhook_controller
from src.core.errors import PayloadTooLarge, TooManyRequests
from src.core.rate_limit import Limit
from src.schemas.webhook import WebhookCreatedOut, WebhookIn, WebhookOut, WebhookUpdate
from src.services.webhook_service import MAX_BODY_BYTES

router = APIRouter(prefix="/orgs/{org_id}/bots/{bot_id}/webhooks", tags=["webhooks"])
# The door apps post events to (ADR 0027): no session, the secret in the URL is the credential.
hooks_router = APIRouter(prefix="/hooks", tags=["webhooks"])


@router.get("")
async def list_webhooks(bot_id: uuid.UUID, access: OrgAccess, db: Db) -> list[WebhookOut]:
    """The bot's webhooks, without their secrets."""
    return await webhook_controller.list_webhooks(db, access, bot_id)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_webhook(
    bot_id: uuid.UUID, body: WebhookIn, access: OrgAccess, db: Db, settings: AppSettings
) -> WebhookCreatedOut:
    """A new webhook (owners and admins). Its URL is in the answer, this once."""
    return await webhook_controller.create_webhook(db, access, bot_id, body, settings)


@router.patch("/{webhook_id}")
async def update_webhook(
    bot_id: uuid.UUID, webhook_id: uuid.UUID, body: WebhookUpdate, access: OrgAccess, db: Db
) -> WebhookOut:
    """Rename it, change what the bot does with its events, or switch it off or on (owners and admins)."""
    return await webhook_controller.update_webhook(db, access, bot_id, webhook_id, body)


@router.post("/{webhook_id}/new-url")
async def new_url(
    bot_id: uuid.UUID, webhook_id: uuid.UUID, access: OrgAccess, db: Db, settings: AppSettings
) -> WebhookCreatedOut:
    """A new URL (owners and admins): the old one stops working at once."""
    return await webhook_controller.new_url(db, access, bot_id, webhook_id, settings)


@router.delete("/{webhook_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_webhook(bot_id: uuid.UUID, webhook_id: uuid.UUID, access: OrgAccess, db: Db) -> None:
    """Remove it (owners and admins)."""
    await webhook_controller.remove_webhook(db, access, bot_id, webhook_id)


@hooks_router.post("/{secret}", status_code=status.HTTP_202_ACCEPTED)
async def receive_event(
    secret: str, request: Request, db: Db, runs: Runs, settings: AppSettings, ip: ClientIp
) -> JSONResponse:
    """An app's event for a bot: a JSON (or text) body of at most 64 KB. 202 once its task is queued;
    404 for an unknown or switched-off webhook; 413 too big; 429 past 30 events a minute (or too many
    tries from one address)."""
    limiter = request.app.state.limiter
    if (wait := limiter.hit((f"hooks-ip:{ip}", Limit(webhook_controller.PER_ADDRESS_PER_MINUTE, 60)))) is not None:
        raise TooManyRequests(webhook_controller.TOO_MANY_TRIES, retry_after_seconds=wait)
    body = await _body(request)
    await webhook_controller.receive_event(db, runs, limiter, secret, body, settings)
    return JSONResponse({"received": True}, status_code=status.HTTP_202_ACCEPTED)


async def _body(request: Request) -> bytes:
    """The body, refused as soon as it says (or turns out) to be over 64 KB: never held whole first."""
    too_big = PayloadTooLarge(f"An event can be at most {MAX_BODY_BYTES // 1024} KB.")
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_BODY_BYTES:
        raise too_big
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY_BYTES:
            raise too_big
    return bytes(body)
