"""Asking for a yes in a messaging app (ADR 0063).

A yes counts for what was on the screen. So everything the action does stands on the card, whole; what can't be shown
whole, can't be taken back, or is about BotDesk itself is decided in BotDesk. The button carries a hash of what the
card said: on a press the card is made again from the database, and if it reads differently now nothing is decided.
Who may decide, and that it's decided once, is the web's own `approval_controller.decide`."""

import hashlib
import json
import re
import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import Access
from src.channels.base import Button, Card, Pressed
from src.channels.deferred import send_job
from src.controllers import approval_controller
from src.core.errors import AppError, NotFound
from src.models import Approval, Bot, ChannelAccount, ChannelApp, ChannelChat, ChannelDelivery, Connection
from src.plugins.platform import PLATFORM_PLUGIN_ID
from src.runtime.runner import RunManager
from src.schemas.approval import ApprovalOut, DecisionIn

# What may be approved there at all. Never what spends, deletes, or changes who can reach what.
RISKS = frozenset({"write-internal", "write-external", "external-send"})
LONGEST = 2_500  # characters on the card, none left out
CHANGED = "This changed. Please look again."
OPEN = "Open in BotDesk"
ONLY_THERE = "Please look at this one in BotDesk."
READ_OUTSIDE = "{bot} read something from outside BotDesk before asking for this."
ITS_LEVEL = "Asked because {bot} is set to “{level}”."
_TRACE = re.compile(r"level=(.+?) · risk=")


def fits(asked: ApprovalOut, lines: Sequence[str]) -> bool:
    """Whether a yes there could mean what it says."""
    return (
        asked.risk_class in RISKS
        and asked.desktop is None  # an agent on somebody's computer
        and asked.second_opinion is None  # something looked wrong to the AI that checked it
        and not asked.filled
        and not asked.tool.startswith((f"{PLATFORM_PLUGIN_ID}.", "local."))
        and not _with_files(asked.args)
        and sum(len(line) for line in lines) <= LONGEST
    )


def _with_files(args: dict[str, Any]) -> bool:
    """A name on a card doesn't show what's in the file."""
    return any(value and ("attach" in name.lower() or "file" in name.lower()) for name, value in args.items())


async def build(
    db: AsyncSession,
    access: Access,
    runs: RunManager,
    approval_id: uuid.UUID,
    *,
    delivery_id: uuid.UUID,
    may_approve: bool,
) -> Card:
    """The card as it is right now, waiting or decided."""
    asked = await approval_controller.get_approval(db, access, runs, approval_id)
    bot = await db.get(Bot, asked.bot_id)
    name = bot.name if bot else "Your bot"
    lines = [f"{line.label}: {line.value}" for line in asked.preview]
    if account := await _account(db, approval_id):
        lines.insert(0, f"Account: {account}")
    about = [_why(asked, name)] if asked.reason or asked.tainted else []
    if asked.second_opinion:
        about.append(f"{asked.second_opinion.checker} checked this: {asked.second_opinion.sentence}")
    if asked.status != "pending":
        shown = lines if sum(map(len, lines)) <= LONGEST else [asked.summary]
        return Card(f"{name}: {asked.title}", [*shown, _decided(asked, access)])
    whole = fits(asked, lines)
    body = lines if whole or sum(map(len, lines)) <= LONGEST else [asked.summary, ONLY_THERE]
    card = Card(f"{name} needs your yes: {asked.title}", [*body, *about])
    can_approve = whole and may_approve
    value = f"{delivery_id}:{_hash(card, can_approve)}"
    buttons = [Button("Approve", "approve", value, look="primary")] if can_approve else []
    url = f"{runs.settings.web_app_url.rstrip('/')}/approvals/{approval_id}"
    buttons += [Button("Deny", "deny", value, look="danger"), Button(OPEN, url=url)]
    return Card(card.title, card.lines, buttons)


def _why(asked: ApprovalOut, bot: str) -> str:
    """The policy's trace as a sentence, like the web's `explainReason`. What we can't read is shown as it is."""
    if asked.tainted:
        return READ_OUTSIDE.format(bot=bot)
    found = _TRACE.search(asked.reason)
    return ITS_LEVEL.format(bot=bot, level=found.group(1)) if found else asked.reason


def _hash(card: Card, can_approve: bool) -> str:
    said = json.dumps([card.title, list(card.lines), can_approve], ensure_ascii=False)
    return hashlib.sha256(said.encode()).hexdigest()[:32]


async def _account(db: AsyncSession, approval_id: uuid.UUID) -> str | None:
    """Whose account it would act with."""
    return await db.scalar(
        select(Connection.account_label)
        .join(Approval, Approval.connection_id == Connection.id)
        .where(Approval.id == approval_id)
    )


def _decided(asked: ApprovalOut, access: Access) -> str:
    you = asked.decided_by is not None and asked.decided_by.id == access.user.id
    who = asked.decided_by.name if asked.decided_by else "someone"
    match asked.status:
        case "approved":
            return "You approved this." if you else f"Approved in BotDesk by {who}."
        case "edited":
            return "You approved this with changes." if you else f"Approved with changes in BotDesk by {who}."
        case "denied":
            return "You said no." if you else f"{who} said no in BotDesk."
        case _:
            return "Nobody answered in time, so it wasn't done."


def approvals_on(app: ChannelApp, account: ChannelAccount) -> bool:
    return app.approvals and account.may_approve


async def press(
    db: AsyncSession, runs: RunManager, app: ChannelApp, account: ChannelAccount, access: Access, pressed: Pressed
) -> None:
    """`account` is who pressed, found by who they are there. The card must have gone to them."""
    delivery_id, _, seen = pressed.value.partition(":")
    found = await db.execute(
        select(ChannelDelivery, ChannelChat)
        .join(ChannelChat, ChannelChat.id == ChannelDelivery.chat_id)
        .where(ChannelDelivery.id == uuid.UUID(delivery_id), ChannelDelivery.subject == "approval")
    )
    row = found.first()
    if row is None:
        return
    delivery, chat = row
    if (
        chat.account_id != account.id
        or chat.channel_app_id != app.id
        or chat.external_chat_id != pressed.chat_id
        or delivery.external_message_id not in (None, pressed.message_id)
    ):
        return
    approval_id, chat_id = delivery.subject_id, chat.id
    delivery.external_message_id = pressed.message_id
    try:
        now = await build(
            db, access, runs, approval_id, delivery_id=delivery.id, may_approve=approvals_on(app, account)
        )
    except NotFound:  # they can't see it any more
        return
    current = next((button.value.partition(":")[2] for button in now.buttons if button.value), None)
    if current is None or (pressed.action == "approve" and current != seen):
        # Decided or expired elsewhere, or not what they looked at: show how it is now, decide nothing.
        delivery.content_hash = "" if current is None else CHANGED
        await runs.queue.defer(send_job(chat_id, pressed.chat_id, again=approval_id), db=db)
        await db.commit()
        return
    if pressed.action == "approve" and not any(button.action == "approve" for button in now.buttons):
        return
    try:
        await approval_controller.decide(
            db, access, runs, approval_id, DecisionIn(decision="approve" if pressed.action == "approve" else "deny")
        )
    except AppError:  # someone was faster, or its time ran out: the card says so next
        await db.rollback()
        await runs.queue.defer(send_job(chat_id, pressed.chat_id, again=approval_id))


async def waiting(db: AsyncSession, access: Access, runs: RunManager, account_id: uuid.UUID) -> list[str]:
    """What waits for this member's yes in the chats they have there, one line each."""
    chats = set(await db.scalars(select(ChannelChat.thread_id).where(ChannelChat.account_id == account_id)))
    pending = await approval_controller.list_approvals(
        db, access, runs, status="pending", bot_id=None, thread_id=None, limit=50, before=None, before_id=None
    )
    names = dict((await db.execute(select(Bot.id, Bot.name).where(Bot.org_id == access.org.id))).tuples().all())
    return [f"{names.get(each.bot_id, 'A bot')}: {each.title}" for each in pending if each.thread_id in chats]
