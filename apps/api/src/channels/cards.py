"""Asking for a yes in a messaging app (ADR 0063).

A yes counts for what was on the screen. So *Approve* is there only for tools that say so themselves, which BotDesk
ships, and only when everything they'll be called with stands on the card, whole. For everything else (what spends or
deletes, other people's servers, a click on a page nobody sees here) the card says what is asked and where to decide.

The button carries a hash of what the card said: on a press the card is made again from the database, and if it reads
differently now nothing is decided. Who may decide, and that it's decided once, is the web's own
`approval_controller.decide`."""

import hashlib
import json
import re
import uuid
from collections.abc import Sequence
from dataclasses import replace
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import Access
from src.channels.base import Button, Card, Field, Pressed, Text
from src.channels.deferred import send_job
from src.controllers import approval_controller
from src.core.errors import AppError, NotFound
from src.models import Approval, Bot, ChannelAccount, ChannelApp, ChannelChat, ChannelDelivery, Connection
from src.plugins.core import OWN_PLUGIN_IDS
from src.plugins.registry import ToolRegistry
from src.runtime.runner import RunManager
from src.schemas.approval import ApprovalOut, DecisionIn

# Never what spends, deletes, or changes who can reach what, whichever tool it is.
RISKS = frozenset({"write-internal", "write-external", "external-send"})
LONGEST = 2_500  # characters on the card, none left out
MOST_FIELDS = 20  # each takes two of the fifty blocks a message has
CHANGED = "This changed. Please look again."
OPEN = "Open in BotDesk"
ONLY_THERE = "Please look at this one in BotDesk."
IN_SHORT = "{bot} needs your yes. Please look at this one in BotDesk."
READ_OUTSIDE = "{bot} read something from outside BotDesk before asking for this."
ITS_LEVEL = "Asked because {bot} is set to “{level}”."
_TRACE = re.compile(r"level=(.+?) · risk=")


def fits(asked: ApprovalOut, fields: Sequence[Field], registry: ToolRegistry) -> bool:
    """Whether a yes there could mean what it says. `registry`: the plugins this server loaded, without the servers
    and APIs an organization added, whatever those call themselves."""
    return (
        _says_so(asked, registry)
        and asked.risk_class in RISKS
        and asked.desktop is None  # an agent on somebody's computer
        and asked.second_opinion is None  # something looked wrong to the AI that checked it
        and not asked.filled
        and not _with_files(asked.args)
        and _has_room(fields)
    )


def _says_so(asked: ApprovalOut, registry: ToolRegistry) -> bool:
    """One of BotDesk's own tools that may be approved there, called with exactly what the card shows: nothing filled
    in unseen, and nothing on it that it won't be called with."""
    tool = registry.get(asked.tool)
    if tool is None or tool.name != asked.tool or tool.plugin_id not in OWN_PLUGIN_IDS or not tool.spec.approve_in_chat:
        return False
    try:
        return bool(tool.spec.args_model.model_validate(asked.args).model_dump(mode="json") == asked.args)
    except ValueError:
        return False


def _has_room(fields: Sequence[Field]) -> bool:
    return len(fields) <= MOST_FIELDS and sum(len(each.name) + len(each.value) for each in fields) <= LONGEST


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
    fields = [Field(line.label, line.value) for line in asked.preview]
    if account := await _account(db, approval_id):
        fields.insert(0, Field("Account", account))
    about = [_why(asked, name)] if asked.reason or asked.tainted else []
    if asked.second_opinion:
        about.append(f"{asked.second_opinion.checker} checked this: {asked.second_opinion.sentence}")
    room = _has_room(fields)
    shown = fields if room else []
    if asked.status != "pending":
        return Card(
            f"{name}: {asked.title}", [*([] if room else [asked.summary]), _decided(asked, access)], fields=shown
        )
    body = [] if room else [asked.summary, ONLY_THERE]
    card = Card(f"{name} needs your yes: {asked.title}", [*body, *about], fields=shown)
    can_approve = may_approve and fits(asked, fields, runs.registry)
    value = f"{delivery_id}:{_hash(card, can_approve)}"
    buttons = [Button("Approve", "approve", value, look="primary")] if can_approve else []
    buttons += [Button("Deny", "deny", value, look="danger"), Button(OPEN, url=_address(runs, approval_id))]
    return replace(card, buttons=buttons)


async def in_short(db: AsyncSession, access: Access, runs: RunManager, approval_id: uuid.UUID) -> Text:
    """When the app over there doesn't take the card: that there's something, and where. Plain words, since nothing
    comes after this: a button it refused once would be refused again, and nobody would know that a bot waits."""
    asked = await approval_controller.get_approval(db, access, runs, approval_id)
    if asked.status != "pending":
        return Card(_decided(asked, access)).in_words
    bot = await db.get(Bot, asked.bot_id)
    button = Button(OPEN, url=_address(runs, approval_id))
    return Card(IN_SHORT.format(bot=bot.name if bot else "Your bot"), buttons=[button]).in_words


def _address(runs: RunManager, approval_id: uuid.UUID) -> str:
    return f"{runs.settings.web_app_url.rstrip('/')}/approvals/{approval_id}"


def _why(asked: ApprovalOut, bot: str) -> str:
    """The policy's trace as a sentence, like the web's `explainReason`. What we can't read is shown as it is."""
    if asked.tainted:
        return READ_OUTSIDE.format(bot=bot)
    found = _TRACE.search(asked.reason)
    return ITS_LEVEL.format(bot=bot, level=found.group(1)) if found else asked.reason


def _hash(card: Card, can_approve: bool) -> str:
    fields = [[each.name, each.value] for each in card.fields]
    said = json.dumps([card.title, fields, list(card.lines), can_approve], ensure_ascii=False)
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
