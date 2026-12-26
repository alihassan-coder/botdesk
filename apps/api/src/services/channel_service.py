"""Slack for an organization and for each member (ADR 0063): the app's keys, who somebody over there is, and what they
may do from there. Only owners and admins touch the keys; everybody connects themselves.

Callers own the transaction, except `check`, which asks Slack and has nothing open."""

import logging
import re
import secrets
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.channels.base import ChannelError, Gone, Pressed, Refused, Sender
from src.channels.hub import ChannelHub
from src.channels.slack.client import SlackKeys, Whoami
from src.channels.slack.manifest import PERMISSIONS
from src.core import security
from src.core.config import Settings
from src.core.database import utcnow
from src.core.errors import BadRequest, Conflict, NotFound, Unavailable
from src.jobs.queue import Job
from src.models import (
    Bot,
    BotTool,
    ChannelAccount,
    ChannelApp,
    ChannelChat,
    ChannelLinkCode,
    Membership,
    Thread,
    User,
)
from src.models.connection import AuditEntry
from src.plugins.platform import PLATFORM_PLUGIN_ID
from src.services import thread_service

logger = logging.getLogger(__name__)

SLACK = "slack"
REFRESH_CHANNEL_APPS = "refresh_channel_apps"
LINK_CODE_LASTS = timedelta(minutes=10)

NOT_SET_UP = "Slack isn't set up for this organization yet."
NOT_CONNECTED = "You haven't connected Slack."
SWAPPED_BOT = "That's the app key. The bot key starts with xoxb."
SWAPPED_APP = "That's the bot key. The app key starts with xapp."
WRONG_BOT_KEY = "Slack doesn't accept this bot key. Copy it again, all of it."
WRONG_APP_KEY = "Slack doesn't accept this app key. Copy it again, all of it."
NO_LINE = (
    "Slack doesn't open a connection for this app key. Give it the scope connections:write, and switch Socket Mode on "
    "in the app's settings."
)
NOT_A_BOT_KEY = "This key isn't an app's bot key. Copy the Bot User OAuth Token."
UNREACHABLE = "Slack didn't answer. Try again in a moment."
SLEEPS = (
    "Slack can't be used on this server yet: it sleeps while there's nothing to do, and then nobody would hear what "
    "you write there."
)
OTHERS = "Another organization on this server already uses this Slack app. Make one of your own."
DIFFERENT_APPS = "These two keys belong to different apps. Copy both from the same one."
REMOVED_THERE = "Slack doesn't accept the app's keys any more. Install the app again and paste both keys."
KEYS_UNREADABLE = "The saved keys can't be read any more. Paste them again."
LINE_REFUSED = "Slack doesn't open a connection for this app. Check that Socket Mode is on in its settings."

_APP_ID = re.compile(r"^xapp-\d+-(A[A-Z0-9]+)-")


# The organization's app


def unavailable(settings: Settings) -> str | None:
    """Why this server can't have Slack at all, whatever the keys. A server that sleeps can't hold a line open; its
    mailbox isn't finished (ADR 0063)."""
    return SLEEPS if settings.worker_sleeps else None


async def app_of(db: AsyncSession, org_id: uuid.UUID) -> ChannelApp | None:
    return (await db.scalars(select(ChannelApp).where(ChannelApp.org_id == org_id, ChannelApp.kind == SLACK))).first()


async def require_app(db: AsyncSession, org_id: uuid.UUID) -> ChannelApp:
    app = await app_of(db, org_id)
    if app is None:
        raise NotFound(NOT_SET_UP)
    return app


async def check(hub: ChannelHub, keys: SlackKeys, *, needs_line: bool = True) -> Whoami:
    """Both keys work and the permissions are there, or a sentence that says what to do. Slack's answers don't say
    which app a bot key belongs to, so whether both are of one app shows when somebody writes (`may_be_two_apps`)."""
    if keys.bot.startswith("xapp"):
        raise BadRequest(SWAPPED_BOT)
    if keys.app.startswith("xoxb"):
        raise BadRequest(SWAPPED_APP)
    try:
        who = await hub.slack.whoami(keys.bot)
    except (Gone, Refused):
        raise BadRequest(WRONG_BOT_KEY) from None
    except ChannelError:
        raise Unavailable(UNREACHABLE) from None
    if not who.bot_id or not who.team_id:
        raise BadRequest(NOT_A_BOT_KEY)
    if who.permissions is not None and (missing := [each for each in PERMISSIONS if each not in who.permissions]):
        raise BadRequest(_missing(missing))
    if not needs_line:
        return who
    try:
        await hub.slack.open_line(keys.app)
    except Gone:
        raise BadRequest(WRONG_APP_KEY) from None
    except Refused:
        raise BadRequest(NO_LINE) from None
    except ChannelError:
        raise Unavailable(UNREACHABLE) from None
    return who


def _missing(permissions: Sequence[str]) -> str:
    listed = ", ".join(f"{each} ({PERMISSIONS[each]})" for each in permissions)
    return (
        f"The app is missing {'a permission' if len(permissions) == 1 else 'permissions'}: {listed}. "
        "Add it under OAuth & Permissions in Slack, install the app again, and copy the new bot key."
    )


async def save_app(
    db: AsyncSession, hub: ChannelHub, *, org_id: uuid.UUID, user_id: uuid.UUID, keys: SlackKeys, who: Whoami
) -> ChannelApp:
    """The same app with new keys keeps everybody's connection, also when it was installed again and has another bot
    there now. Another app starts from nothing."""
    about = {
        "team_id": who.team_id,
        "url": who.url,
        "bot_id": who.bot_id,
        "bot_user_id": who.bot_user_id,
        "app_id": found.group(1) if (found := _APP_ID.match(keys.app)) else "",
    }
    external_id = f"{who.team_id}/{about['app_id'] or who.bot_id}"
    app = await app_of(db, org_id)
    if app is not None and not _same_app(app.about, about):
        await db.delete(app)
        await db.flush()
        app = None
    if app is None:
        app = ChannelApp(kind=SLACK, external_id=external_id, org_id=org_id, created_by=user_id, keys_version=0)
        db.add(app)
    app.name, app.about, app.sealed_keys, app.external_id = who.team, about, hub.seal(keys), external_id
    app.keys_version += 1
    app.state, app.last_error, app.shared_since = "on", None, None
    try:
        await db.flush()
    except IntegrityError:
        raise Conflict(OTHERS) from None
    _audit(db, org_id, user_id, "slack.keys_saved", app.id, {"workspace": who.team})
    return app


def _same_app(before: Mapping[str, Any], now: Mapping[str, Any]) -> bool:
    """Slack's id for the app says it. The id of its bot can change when it's installed again, so that only counts
    where the app's isn't known."""
    by = "app_id" if before.get("app_id") and now["app_id"] else "bot_id"
    return bool(before["team_id"] == now["team_id"] and before[by] == now[by])


async def set_approvals(db: AsyncSession, app: ChannelApp, *, user_id: uuid.UUID, allowed: bool) -> None:
    if app.approvals != allowed and app.org_id:
        app.approvals = allowed
        _audit(db, app.org_id, user_id, "slack.approvals_changed", app.id, {"allowed": allowed})


async def remove_app(db: AsyncSession, app: ChannelApp, *, user_id: uuid.UUID) -> None:
    """Everything about Slack goes with it: who is who, open codes, which thread is which chat. The chats stay."""
    if app.org_id:
        _audit(db, app.org_id, user_id, "slack.removed", app.id, {"workspace": app.name})
    await db.delete(app)
    await db.flush()


async def make_worthless(hub: ChannelHub, app: ChannelApp) -> None:
    """After it's removed here: the bot key stops working in Slack too. Best effort, the app itself stays there."""
    try:
        await hub.slack.call("auth.revoke", hub.keys_of(app).bot)
    except Exception as error:
        logger.warning("A removed Slack app's key wasn't revoked (%s)", type(error).__name__)


async def broken(db: AsyncSession, app_id: uuid.UUID, why: str) -> None:
    """It can't go on until a person does something. Said in Settings."""
    await db.execute(update(ChannelApp).where(ChannelApp.id == app_id).values(state="broken", last_error=why))


async def may_be_two_apps(db: AsyncSession, app_id: uuid.UUID) -> None:
    """Something looks as if the two keys were of different apps. Settings says so, and it goes on working: a wrong
    guess must not switch Slack off."""
    await db.execute(
        update(ChannelApp).where(ChannelApp.id == app_id, ChannelApp.state == "on").values(last_error=DIFFERENT_APPS)
    )


def refresh_job() -> Job:
    """Tells the listener that an app came, went or has other keys. Deferred with the change, in its transaction."""
    return Job(REFRESH_CHANNEL_APPS, queueing_lock=REFRESH_CHANNEL_APPS)


# Who somebody is


async def account_there(db: AsyncSession, app_id: uuid.UUID, external_user_id: str) -> ChannelAccount | None:
    return await db.scalar(
        select(ChannelAccount).where(
            ChannelAccount.channel_app_id == app_id, ChannelAccount.external_user_id == external_user_id
        )
    )


async def account_here(db: AsyncSession, app_id: uuid.UUID, user_id: uuid.UUID) -> ChannelAccount | None:
    return await db.scalar(
        select(ChannelAccount).where(ChannelAccount.channel_app_id == app_id, ChannelAccount.user_id == user_id)
    )


async def require_account(db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID) -> ChannelAccount:
    app = await app_of(db, org_id)
    account = await account_here(db, app.id, user_id) if app else None
    if account is None:
        raise NotFound(NOT_CONNECTED)
    return account


async def people(db: AsyncSession, app_id: uuid.UUID) -> int:
    return await db.scalar(select(func.count(ChannelAccount.id)).where(ChannelAccount.channel_app_id == app_id)) or 0


async def new_code(db: AsyncSession, app: ChannelApp, user_id: uuid.UUID) -> tuple[str, datetime]:
    """A code this member can connect one Slack account with. The one from before stops working."""
    code, now = security.new_link_code(), utcnow()
    kept = {
        "code_hash": security.hash_link_code(code),
        "expires_at": now + LINK_CODE_LASTS,
        "created_at": now,
        "claimed_by": None,
    }
    mine = (ChannelLinkCode.channel_app_id == app.id, ChannelLinkCode.user_id == user_id)
    replace = update(ChannelLinkCode).where(*mine).values(**kept)
    if await db.scalar(replace.returning(ChannelLinkCode.id)) is None:
        try:
            async with db.begin_nested():
                db.add(ChannelLinkCode(channel_app_id=app.id, user_id=user_id, **kept))
        except IntegrityError:  # a double click: the other press made the row
            await db.execute(replace)
    return code, now + LINK_CODE_LASTS


async def open_code(db: AsyncSession, app_id: uuid.UUID, user_id: uuid.UUID) -> ChannelLinkCode | None:
    return await db.scalar(
        select(ChannelLinkCode).where(
            ChannelLinkCode.channel_app_id == app_id,
            ChannelLinkCode.user_id == user_id,
            ChannelLinkCode.expires_at > utcnow(),
        )
    )


@dataclass(frozen=True)
class Claim:
    code_id: uuid.UUID
    user: User


async def claim(db: AsyncSession, app: ChannelApp, code: str, sender: Sender) -> Claim | None:
    """Somebody over there sent this code. From now on only they can say yes to it. A wrong, a used, an expired and
    somebody else's code are the same to us, and to them."""
    row = await db.scalar(
        update(ChannelLinkCode)
        .where(
            ChannelLinkCode.channel_app_id == app.id,
            ChannelLinkCode.code_hash == security.hash_link_code(code),
            ChannelLinkCode.expires_at > utcnow(),
            (ChannelLinkCode.claimed_by.is_(None)) | (ChannelLinkCode.claimed_by == sender.user_id),
        )
        .values(claimed_by=sender.user_id)
        .returning(ChannelLinkCode)
        .execution_options(populate_existing=True)
    )
    if row is None:
        return None
    user = await _member(db, app, row.user_id)
    return Claim(row.id, user) if user else None


async def someone_elses_code(db: AsyncSession, app: ChannelApp, code_id: uuid.UUID, sender: Sender) -> bool:
    row = await db.scalar(
        select(ChannelLinkCode).where(ChannelLinkCode.id == code_id, ChannelLinkCode.channel_app_id == app.id)
    )
    return row is not None and row.claimed_by != sender.user_id


async def refuse_code(db: AsyncSession, app: ChannelApp, code_id: uuid.UUID, sender: Sender) -> None:
    """No, pressed by whoever sent it: the code is used up."""
    await db.execute(
        delete(ChannelLinkCode).where(
            ChannelLinkCode.id == code_id,
            ChannelLinkCode.channel_app_id == app.id,
            ChannelLinkCode.claimed_by == sender.user_id,
        )
    )


async def link(db: AsyncSession, app: ChannelApp, code_id: uuid.UUID, press: Pressed) -> tuple[ChannelAccount, User]:
    """Yes, pressed by whoever sent the code. Uses it up. `NotFound` when it isn't theirs or its time is over."""
    user_id = await db.scalar(
        delete(ChannelLinkCode)
        .where(
            ChannelLinkCode.id == code_id,
            ChannelLinkCode.channel_app_id == app.id,
            ChannelLinkCode.claimed_by == press.sender.user_id,
            ChannelLinkCode.expires_at > utcnow(),
        )
        .returning(ChannelLinkCode.user_id)
    )
    user = await _member(db, app, user_id) if user_id else None
    if user is None:
        raise NotFound(NOT_CONNECTED)
    await db.execute(  # they had another Slack account connected: this one takes its place
        delete(ChannelAccount).where(ChannelAccount.channel_app_id == app.id, ChannelAccount.user_id == user.id)
    )
    account = ChannelAccount(
        channel_app_id=app.id,
        external_user_id=press.sender.user_id,
        external_team_id=press.sender.team_id,
        external_dm_id=press.chat_id,
        user_id=user.id,
        shown_name=press.sender.shown_name,
        linked_at=press.at,
    )
    db.add(account)
    try:
        await db.flush()
    except IntegrityError:
        raise Conflict("This Slack account is connected to someone else in BotDesk.") from None
    if app.org_id:
        _audit(db, app.org_id, user.id, "slack.member_connected", app.id, {"name": press.sender.shown_name})
    return account, user


async def unlink(db: AsyncSession, app: ChannelApp, account: ChannelAccount) -> None:
    """Which threads are which chats goes too, and with it every open button there. The chats stay in BotDesk."""
    if app.org_id:
        _audit(db, app.org_id, account.user_id, "slack.member_disconnected", app.id, {"name": account.shown_name})
    await db.delete(account)
    await db.flush()


async def forget_member(db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """They left the organization: neither their connection nor an open code lets them in again."""
    apps = select(ChannelApp.id).where(ChannelApp.org_id == org_id)
    for table in (ChannelAccount, ChannelLinkCode):
        await db.execute(delete(table).where(table.channel_app_id.in_(apps), table.user_id == user_id))


async def forget_codes(db: AsyncSession, user_id: uuid.UUID) -> None:
    await db.execute(delete(ChannelLinkCode).where(ChannelLinkCode.user_id == user_id))


async def forget_everywhere(db: AsyncSession, user_id: uuid.UUID) -> None:
    """Their password was reset: somebody else may have been in the account, and connected a Slack of their own."""
    await forget_codes(db, user_id)
    await db.execute(delete(ChannelAccount).where(ChannelAccount.user_id == user_id))


async def _member(db: AsyncSession, app: ChannelApp, user_id: uuid.UUID) -> User | None:
    if app.org_id is None:
        return None
    member = Membership.user_id == User.id, Membership.org_id == app.org_id
    return await db.scalar(select(User).join(Membership, member[0] & member[1]).where(User.id == user_id))


# Which bot


async def bots(db: AsyncSession, org_id: uuid.UUID) -> list[Bot]:
    return list(await db.scalars(select(Bot).where(Bot.org_id == org_id).order_by(Bot.created_at, Bot.id)))


async def answers_first(db: AsyncSession, org_id: uuid.UUID, account: ChannelAccount) -> Bot | None:
    """Who gets a new message that names nobody: the member's choice, else the Manager, else the first bot hired."""
    if account.first_bot_id:
        chosen = await db.get(Bot, account.first_bot_id)
        if chosen and chosen.org_id == org_id:
            return chosen
    manager = await db.scalar(
        select(Bot)
        .join(BotTool, BotTool.bot_id == Bot.id)
        .where(Bot.org_id == org_id, BotTool.plugin_id == PLATFORM_PLUGIN_ID, BotTool.enabled)
        .order_by(Bot.created_at)
        .limit(1)
    )
    if manager:
        return manager
    return await db.scalar(select(Bot).where(Bot.org_id == org_id).order_by(Bot.created_at, Bot.id).limit(1))


async def choose_first(db: AsyncSession, org_id: uuid.UUID, account: ChannelAccount, bot_id: uuid.UUID | None) -> None:
    if bot_id is not None:
        bot = await db.get(Bot, bot_id)
        if bot is None or bot.org_id != org_id:
            raise NotFound("Bot not found.")
    account.first_bot_id = bot_id


async def is_in_slack(db: AsyncSession, thread_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    """Whether what happens in this chat reaches this member in Slack anyway."""
    found = await db.scalar(
        select(ChannelChat.id)
        .join(ChannelAccount, ChannelAccount.id == ChannelChat.account_id)
        .join(ChannelApp, ChannelApp.id == ChannelChat.channel_app_id)
        .where(ChannelChat.thread_id == thread_id, ChannelAccount.user_id == user_id, ChannelApp.state == "on")
    )
    return found is not None


async def begin_beside(
    db: AsyncSession, thread_id: uuid.UUID, *, user_id: uuid.UUID, bot: Bot, title: str
) -> Thread | None:
    """A chat for work that was set up in this one, when this one began in a messaging app: what comes of it arrives
    there too, in a thread of its own that begins with the bot's first words. None: that's not such a chat."""
    here = await db.scalar(
        select(ChannelChat)
        .join(ChannelAccount, ChannelAccount.id == ChannelChat.account_id)
        .where(ChannelChat.thread_id == thread_id, ChannelAccount.user_id == user_id)
    )
    app = await db.get(ChannelApp, here.channel_app_id) if here else None
    if here is None or app is None:
        return None
    thread = await thread_service.begin_dm(db, user_id=user_id, bot=bot, title=title, began_in=app.kind)
    db.add(
        ChannelChat(
            channel_app_id=app.id,
            account_id=here.account_id,
            thread_id=thread.id,
            external_chat_id=here.external_chat_id,
        )
    )
    await db.flush()
    return thread


def new_mark() -> str:
    """Other apps in that workspace could read it, so it's only a random number."""
    return secrets.token_hex(12)


def _audit(
    db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID, action: str, app_id: uuid.UUID, details: dict[str, object]
) -> None:
    db.add(
        AuditEntry(
            org_id=org_id,
            actor_user_id=user_id,
            action=action,
            target_kind="slack",
            target_id=app_id,
            details=details,
        )
    )
