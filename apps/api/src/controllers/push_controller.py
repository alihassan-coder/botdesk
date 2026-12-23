"""Notifications on people's phones (ADR 0048): switch this device on, choose what to hear, try it."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import utcnow
from src.core.errors import Conflict, NotFound
from src.core.rate_limit import RateLimiter
from src.models import User
from src.runtime.runner import RunManager
from src.schemas.push import LookingIn, PushDeviceIn, PushDeviceOut, PushKinds, PushKindsIn, PushOut
from src.services import auth_limits, push_notices, push_service

NOT_REACHED = "We couldn't reach this device's notification service just now. Try again in a minute."
GONE = "This device stopped taking notifications from BotDesk. Switch them on again."


async def read(db: AsyncSession, runs: RunManager, user: User, token: str | None) -> PushOut:
    key = await push_service.public_key(db, runs.push.box)
    await db.commit()  # the key, the first time
    here = await push_service.session_id(db, token)
    devices = await push_service.devices(db, user.id)
    kinds = (await push_service.settings_of(db, [user.id]))[user.id]
    return PushOut(
        public_key=key,
        kinds=PushKinds.model_validate(kinds),
        devices=[
            PushDeviceOut(
                id=device.id, name=device.name, added_at=device.created_at, this_device=device.session_id == here
            )
            for device in devices
        ],
    )


async def switch_on(
    db: AsyncSession, runs: RunManager, user: User, token: str | None, body: PushDeviceIn, *, limiter: RateLimiter
) -> PushOut:
    auth_limits.switch_on_push(limiter, user_id=user.id)
    device = push_service.NewDevice(
        endpoint=body.endpoint, p256dh=body.keys.p256dh, auth=body.keys.auth, name=body.name
    )
    await push_service.switch_on(db, user_id=user.id, session=await push_service.session_id(db, token), device=device)
    await db.commit()
    return await read(db, runs, user, token)


async def switch_off(db: AsyncSession, user: User, device_id: uuid.UUID) -> None:
    await push_service.switch_off(db, user_id=user.id, device_id=device_id)
    await db.commit()


async def change_kinds(db: AsyncSession, runs: RunManager, user: User, token: str | None, body: PushKindsIn) -> PushOut:
    await push_service.change_settings(db, user.id, body.model_dump(exclude_none=True))
    await db.commit()
    return await read(db, runs, user, token)


async def try_it(db: AsyncSession, runs: RunManager, user: User, token: str | None, *, limiter: RateLimiter) -> None:
    """Sent at once, not through the queue: whoever asked is looking at their phone."""
    auth_limits.try_push(limiter, user_id=user.id)
    here = await push_service.session_id(db, token)
    device = next((d for d in await push_service.devices(db, user.id) if d.session_id == here), None)
    key = await push_service.private_key(db, runs.push.box)
    if device is None or key is None:
        raise NotFound(push_service.NOT_ON_HERE)
    await db.commit()  # a push service can take seconds: don't hold a connection for it
    delivery = await runs.push.send(device, push_notices.hello(), key=key, now=utcnow())
    if delivery.state == "gone":
        await push_service.forget(db, device.id)
        await db.commit()
        raise Conflict(GONE)
    if delivery.state != "sent":
        raise Conflict(NOT_REACHED)


async def look(db: AsyncSession, token: str | None, body: LookingIn) -> None:
    await push_service.look(db, await push_service.session_id(db, token), looking=body.looking)
    await db.commit()
