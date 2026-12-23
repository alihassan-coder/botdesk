"""People's devices with notifications on, what they want to hear, whether they're looking, and the
server's key (Web Push, ADR 0048). Who is told what is `push_notices`; the sending is `push_sender`.
Callers own the transaction.
"""

import logging
import uuid
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import delete, exists, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.core import security, web_push
from src.core.config import Settings
from src.core.database import utcnow
from src.core.errors import BadRequest, Conflict, NotFound
from src.core.secrets import SecretBox, SecretUnreadable, build_secret_box
from src.core.web_push import BadSubscription
from src.models import Membership, PushKey, PushNotice, PushSettings, PushSubscription, Run, Session

log = logging.getLogger(__name__)

PUSH_PURPOSE = b"botdesk:push:v1"
THE_KEY = 1  # `push_keys` holds one row
MAX_DEVICES = 10  # per person; the one switched on longest ago makes room
# The web says "looking" every half minute while someone uses BotDesk with its page in view. After this
# long without it they've gone.
LOOKING = timedelta(seconds=75)

NOT_A_DEVICE = "Your browser gave an address for notifications that BotDesk can't use. Try another browser."
JUST_SWITCHED_ON = "Notifications were just switched on for this device. Reload the page."
NO_SESSION = "Sign in again to switch notifications on."
NOT_ON_HERE = "Notifications aren't on for this device."


# The server's key


def push_box(settings: Settings) -> SecretBox:
    return build_secret_box(settings, purpose=PUSH_PURPOSE)


async def public_key(db: AsyncSession, box: SecretBox) -> str:
    """What browsers subscribe with. Made the first time anyone asks, so nobody sets anything up. One that
    can't be read any more (SECRET_KEY changed) makes room for a new one: the devices were tied to it, and
    each switches itself on again the next time BotDesk is opened there."""
    row = await db.get(PushKey, THE_KEY)
    if row is not None:
        try:
            box.decrypt(row.encrypted_private_key)
            return row.public_key
        except SecretUnreadable:
            log.warning("The key for phone notifications can't be read (did SECRET_KEY change?): making a new one.")
            await db.execute(delete(PushSubscription))
            await db.delete(row)
            await db.flush()
    private = web_push.new_private_key()
    made = PushKey(id=THE_KEY, public_key=web_push.public_key(private), encrypted_private_key=box.encrypt(private))
    try:
        async with db.begin_nested():
            db.add(made)
            await db.flush()
    except IntegrityError:  # another process made one a moment ago: that's the key
        return (await db.scalars(select(PushKey.public_key).where(PushKey.id == THE_KEY))).one()
    return made.public_key


async def private_key(db: AsyncSession, box: SecretBox) -> str | None:
    """To sign with; None when there's no key that can be read (then there's no device to send to either)."""
    sealed = await db.scalar(select(PushKey.encrypted_private_key).where(PushKey.id == THE_KEY))
    if sealed is None:
        return None
    try:
        return box.decrypt(sealed)
    except SecretUnreadable:
        log.warning("Phone notifications can't be sent: their key can't be read (did SECRET_KEY change?).")
        return None


# Devices


async def session_id(db: AsyncSession, token: str | None) -> uuid.UUID:
    """This device's sign-in."""
    found = await db.scalar(select(Session.id).where(Session.token_hash == security.hash_token(token or "")))
    if found is None:
        raise BadRequest(NO_SESSION)
    return found


async def devices(db: AsyncSession, user_id: uuid.UUID) -> list[PushSubscription]:
    """The person's devices that are still signed in, newest first."""
    rows = await db.scalars(
        select(PushSubscription)
        .join(Session, Session.id == PushSubscription.session_id)
        .where(PushSubscription.user_id == user_id, Session.expires_at > utcnow())
        .order_by(PushSubscription.created_at.desc(), PushSubscription.id)
    )
    return list(rows)


@dataclass(frozen=True)
class NewDevice:
    endpoint: str
    p256dh: str
    auth: str
    name: str


async def switch_on(db: AsyncSession, *, user_id: uuid.UUID, session: uuid.UUID, device: NewDevice) -> None:
    """Notifications on for this device. Doing it again changes nothing; a new address replaces the old
    one, and an address another sign-in had (someone else used this phone) is now this one's."""
    try:
        web_push.check_endpoint(device.endpoint)
        web_push.check_keys(device.p256dh, device.auth)
    except BadSubscription as error:
        raise BadRequest(NOT_A_DEVICE) from error
    values = {"endpoint": device.endpoint, "p256dh": device.p256dh, "auth": device.auth, "name": device.name}
    mine = await db.scalar(select(PushSubscription).where(PushSubscription.session_id == session))
    if mine is not None and mine.user_id == user_id and mine.endpoint == device.endpoint:
        for name, value in values.items():
            setattr(mine, name, value)
        return
    await db.execute(
        delete(PushSubscription).where(
            (PushSubscription.session_id == session) | (PushSubscription.endpoint == device.endpoint)
        )
    )
    try:
        async with db.begin_nested():
            db.add(PushSubscription(user_id=user_id, session_id=session, **values))
            await db.flush()
    except IntegrityError as error:  # a double click
        raise Conflict(JUST_SWITCHED_ON) from error
    await _make_room(db, user_id)


async def _make_room(db: AsyncSession, user_id: uuid.UUID) -> None:
    oldest = await db.scalars(
        select(PushSubscription.id)
        .where(PushSubscription.user_id == user_id)
        .order_by(PushSubscription.created_at.desc(), PushSubscription.id)
        .offset(MAX_DEVICES)
    )
    if ids := list(oldest):
        await db.execute(delete(PushSubscription).where(PushSubscription.id.in_(ids)))


async def switch_off(db: AsyncSession, *, user_id: uuid.UUID, device_id: uuid.UUID) -> None:
    gone = await db.execute(
        delete(PushSubscription)
        .where(PushSubscription.id == device_id, PushSubscription.user_id == user_id)
        .returning(PushSubscription.id)
    )
    if gone.first() is None:
        raise NotFound(NOT_ON_HERE)


async def forget(db: AsyncSession, device_id: uuid.UUID) -> None:
    """Its push service says it's gone: BotDesk was removed there, or notifications switched off."""
    await db.execute(delete(PushSubscription).where(PushSubscription.id == device_id))


async def anyone_has_one(db: AsyncSession, org_id: uuid.UUID) -> bool:
    """Whether anybody in the organization has a device with notifications on. Most have none: then nothing
    is queued for them at all."""
    found = exists().where(PushSubscription.user_id == Membership.user_id, Membership.org_id == org_id)
    return bool(await db.scalar(select(found)))


# What they want to hear


async def settings_of(db: AsyncSession, user_ids: Collection[uuid.UUID]) -> dict[uuid.UUID, PushSettings]:
    """Everyone's; those who never changed any get all of them."""
    rows = await db.scalars(select(PushSettings).where(PushSettings.user_id.in_(user_ids)))
    saved = {row.user_id: row for row in rows}
    return {
        user_id: saved.get(user_id) or PushSettings(user_id=user_id, approvals=True, finished=True, stuck=True)
        for user_id in user_ids
    }


async def change_settings(db: AsyncSession, user_id: uuid.UUID, changes: dict[str, bool]) -> None:
    row = (await settings_of(db, [user_id]))[user_id]
    for name, wanted in changes.items():
        setattr(row, name, wanted)
    if row in db:
        return
    try:
        async with db.begin_nested():
            db.add(row)
    except IntegrityError:  # their first two switches, pressed together: the other made the row
        await db.execute(update(PushSettings).where(PushSettings.user_id == user_id).values(**changes))


# Told again


async def forget_told(db: AsyncSession, run: Run) -> None:
    """A run that goes on after it failed or stopped early (Try again, Continue) ends once more: that's news."""
    await db.execute(
        delete(PushNotice).where(
            PushNotice.user_id == run.requester_id,
            PushNotice.kind.in_(("finished", "failed")),
            PushNotice.subject_id == run.id,
        )
    )


# Looking


async def look(db: AsyncSession, session: uuid.UUID, *, looking: bool) -> None:
    """Someone is using BotDesk on this device now, or they looked away."""
    await db.execute(update(Session).where(Session.id == session).values(looked_at=utcnow() if looking else None))


async def looking_now(db: AsyncSession, user_ids: Collection[uuid.UUID], now: datetime) -> set[uuid.UUID]:
    """Who of them is using BotDesk at this moment, on any device."""
    rows = await db.scalars(
        select(Session.user_id).where(
            Session.user_id.in_(user_ids), Session.looked_at > now - LOOKING, Session.expires_at > now
        )
    )
    return set(rows)
