"""Follow-ups (ADR 0054): a bot comes back to a chat by itself, once, at a time it set.

A bot sets one with a tool (`follow_up_tools`). When it's due, the every-minute `fire_follow_ups` job:

1. Checks that its person is still in the organization and in the chat, its bot too, and that follow-ups are
   still switched on for the bot. Otherwise it's cancelled with the reason.
2. Checks the budget. Over it, the follow-up is `missed`: the chat says so, and its person may still run it.
3. Posts a system message "Follow-up: {title}" in the chat, with the bot's own note in a `follow-up-run` part, and
   queues a run (hop 0) that answers it: for the same person, capped at the security level of the run that set it,
   and tainted when that run had read outside text.

One that came due while the server was down runs once when it's back.

**Chains.** A run that came back may set the next follow-up. All of one chain share `chain_id`, and a chain ends: at
the date the person gave (`until`), and after so many times (`most_times`); the last run is told so. A bot that had
read outside text when it set the end gets fewer: the date may be that text's, not the person's. A check that found
nothing new moves its own follow-up on (`check_again`) and ends without a message (`Run.quiet`).
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import ColumnElement, delete, exists, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import Settings
from src.core.errors import Conflict, Forbidden, NotFound
from src.core.time_zones import time_zone
from src.models import BotTool, Membership, Message, Run, Thread, ThreadParticipant
from src.models.follow_up import FollowUp
from src.plugins.follow_ups import FOLLOW_UPS_PLUGIN_ID
from src.schemas.follow_up import FollowUpOut
from src.services import run_service, thread_service, tool_execution_service, usage_service
from src.services.follow_up_when import SOONEST, in_words
from src.services.run_event_service import add_event, lock_chat, thread_lock_key

MAX_IN_CHAT = 10  # waiting at once
MAX_PER_BOT = 30
MAX_TIMES = 5  # how often one chain comes back when nobody gave an end
MAX_TIMES_UNTIL = 200  # and when somebody did
MAX_TIMES_AFTER_READING = 20  # and when the run that set the end had read outside text: a daily look for weeks
MOST_STEPS_BACK = 20  # from a run to the one whose words started it
SHOWN_IN_CHAT = 200  # a chat's follow-ups that its cards can show, the newest first

NOT_FOUND = "This follow-up doesn't exist."
NOT_WAITING = "This follow-up isn't waiting any more."
ONLY_ITS_PERSON = "Only the person it's for can run it now: it acts for them."
SWITCHED_OFF = "Follow-ups were switched off for this bot."
PERSON_LEFT = "The person it was for isn't in this chat any more."
BOT_LEFT = "Its bot isn't in this chat any more."


# Chains


@dataclass(frozen=True)
class Chain:
    """What has come of one request so far: how often the bot came back for it, and how often it still may."""

    id: uuid.UUID
    until: datetime | None = None
    used: int = 0  # times it came back, and those waiting
    most: int = MAX_TIMES
    asked_in_run_id: uuid.UUID | None = None

    @property
    def left(self) -> int:
        """How many more follow-ups it may set."""
        return max(self.most - self.used, 0)

    def is_over(self, now: datetime) -> bool:
        return self.left == 0 or (self.until is not None and now + SOONEST > self.until)


def most_times(*, until: datetime | None, tainted: bool) -> int:
    """How often a chain that begins now may come back in all. `tainted`: the run that begins it."""
    if until is None:
        return MAX_TIMES
    return MAX_TIMES_AFTER_READING if tainted else MAX_TIMES_UNTIL


async def chain_of(db: AsyncSession, follow_up: FollowUp) -> Chain:
    waiting = FollowUp.status == "waiting"
    used = await db.scalar(
        select(func.sum(FollowUp.times) + func.count().filter(waiting)).where(FollowUp.chain_id == follow_up.chain_id)
    )
    return Chain(follow_up.chain_id, follow_up.until, int(used or 0), follow_up.most_times, follow_up.asked_in_run_id)


async def behind(db: AsyncSession, run: Run) -> FollowUp | None:
    """The follow-up this run goes back to: its own, or that of the run whose words started it."""
    current: Run | None = run
    for _ in range(MOST_STEPS_BACK):
        if current is None:
            return None
        if current.follow_up_id is not None:
            return await db.get(FollowUp, current.follow_up_id)
        current = await db.get(Run, current.parent_run_id) if current.parent_run_id else None
    return None


# Reading


def _in_its_chat(user_id: uuid.UUID) -> ColumnElement[bool]:
    return exists().where(
        ThreadParticipant.thread_id == FollowUp.thread_id,
        ThreadParticipant.participant_type == "user",
        ThreadParticipant.participant_id == user_id,
    )


async def list_for(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    user_id: uuid.UUID,
    thread_id: uuid.UUID | None = None,
    bot_id: uuid.UUID | None = None,
    waiting: bool = False,
) -> list[FollowUp]:
    """Those in the chats this person is in: the waiting ones by when they're due, else the newest first."""
    query = select(FollowUp).where(FollowUp.org_id == org_id, _in_its_chat(user_id))
    if thread_id is not None:
        query = query.where(FollowUp.thread_id == thread_id)
    if bot_id is not None:
        query = query.where(FollowUp.bot_id == bot_id)
    if waiting:
        query = query.where(FollowUp.status == "waiting").order_by(FollowUp.due_at)
    else:
        query = query.order_by(FollowUp.created_at.desc())
    return list(await db.scalars(query.limit(SHOWN_IN_CHAT)))


async def get_for(db: AsyncSession, *, org_id: uuid.UUID, user_id: uuid.UUID, follow_up_id: uuid.UUID) -> FollowUp:
    """One in a chat this person is in, locked until the caller commits."""
    thread_id = await db.scalar(
        select(FollowUp.thread_id).where(FollowUp.id == follow_up_id, FollowUp.org_id == org_id, _in_its_chat(user_id))
    )
    if thread_id is None:
        raise NotFound(NOT_FOUND)
    await lock_chat(db, thread_id)  # the chat first, as a run in it takes it
    found = await _locked(db, follow_up_id)
    if found is None:
        raise NotFound(NOT_FOUND)
    return found


async def _locked(db: AsyncSession, follow_up_id: uuid.UUID) -> FollowUp | None:
    return await db.scalar(
        select(FollowUp).where(FollowUp.id == follow_up_id).with_for_update().execution_options(populate_existing=True)
    )


async def waiting_of(db: AsyncSession, *, thread_id: uuid.UUID, bot_id: uuid.UUID) -> list[FollowUp]:
    query = select(FollowUp).where(
        FollowUp.thread_id == thread_id, FollowUp.bot_id == bot_id, FollowUp.status == "waiting"
    )
    return list(await db.scalars(query.order_by(FollowUp.due_at)))


async def count_waiting(db: AsyncSession, *where: ColumnElement[bool]) -> int:
    return int(await db.scalar(select(func.count()).where(FollowUp.status == "waiting", *where)) or 0)


def changed(db: AsyncSession, follow_up: FollowUp) -> None:
    """Tell everyone with the chat open how it stands now. The caller commits, then announces the chat."""
    data = {"followUp": FollowUpOut.model_validate(follow_up).model_dump(mode="json", by_alias=True)}
    add_event(
        db, org_id=follow_up.org_id, thread_id=follow_up.thread_id, run_id=None, kind="follow_up_updated", data=data
    )


# Cancelling


def cancel(db: AsyncSession, follow_up: FollowUp, *, reason: str | None = None) -> None:
    """`reason` when nobody asked for it (their account left, say). The caller holds its lock and commits."""
    if follow_up.status not in ("waiting", "missed"):
        raise Conflict(NOT_WAITING)
    follow_up.status, follow_up.reason = "cancelled", reason
    changed(db, follow_up)


async def cancel_all(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    reason: str,
    bot_id: uuid.UUID | None = None,
    requester_id: uuid.UUID | None = None,
    thread_id: uuid.UUID | None = None,
) -> set[uuid.UUID]:
    """Everything still waiting of this bot, this person or both, in this chat or in all of them. Returns the chats
    to announce. In a transaction of its own, which the caller commits. (Firing checks the same things again, so
    one set at this very moment is caught when it's due.)"""
    which = [FollowUp.org_id == org_id, FollowUp.status.in_(("waiting", "missed"))]
    if bot_id is not None:
        which.append(FollowUp.bot_id == bot_id)
    if requester_id is not None:
        which.append(FollowUp.requester_id == requester_id)
    if thread_id is not None:
        which.append(FollowUp.thread_id == thread_id)
    chats = set(await db.scalars(select(FollowUp.thread_id).where(*which)))
    for chat in sorted(chats, key=thread_lock_key):  # the chats first, in order, as a run in one takes it
        await lock_chat(db, chat)
    found = list(await db.scalars(select(FollowUp).where(*which, FollowUp.thread_id.in_(chats)).with_for_update()))
    for follow_up in found:
        cancel(db, follow_up, reason=reason)
    return {follow_up.thread_id for follow_up in found}


# Firing


async def due(db: AsyncSession, now: datetime) -> list[uuid.UUID]:
    query = select(FollowUp.id).where(FollowUp.status == "waiting", FollowUp.due_at <= now)
    return list(await db.scalars(query.order_by(FollowUp.due_at, FollowUp.id)))


async def next_due(db: AsyncSession, after: datetime) -> datetime | None:
    """When the next follow-up is `due`, later than `after`."""
    query = select(func.min(FollowUp.due_at)).where(FollowUp.status == "waiting", FollowUp.due_at > after)
    return await db.scalar(query)


@dataclass(frozen=True)
class Fired:
    run: Run | None = None  # the queued run to start before the commit; None if nothing started
    thread_id: uuid.UUID | None = None  # the chat to announce after it; None: nothing happened


async def fire_when_due(db: AsyncSession, follow_up_id: uuid.UUID, *, now: datetime, settings: Settings) -> Fired:
    """The every-minute job, for one due follow-up. Safe to run twice, and on two workers at once: its row is
    locked, must still be waiting and due, and stops waiting here. The caller starts the run, then commits."""
    thread_id = await db.scalar(select(FollowUp.thread_id).where(FollowUp.id == follow_up_id))
    if thread_id is None:
        return Fired()
    await lock_chat(db, thread_id)
    follow_up = await _locked(db, follow_up_id)
    if follow_up is None or follow_up.status != "waiting" or follow_up.due_at > now:
        return Fired()
    if over := await _cant(db, follow_up):
        cancel(db, follow_up, reason=over)
        return Fired(thread_id=follow_up.thread_id)
    if stop := await _over_budget(db, follow_up, now):
        follow_up.status, follow_up.reason = "missed", stop
        changed(db, follow_up)
        await show_card(db, follow_up)
        return Fired(thread_id=follow_up.thread_id)
    return Fired(await _start(db, follow_up, now=now, settings=settings), follow_up.thread_id)


async def run_now(
    db: AsyncSession, follow_up: FollowUp, *, user_id: uuid.UUID, now: datetime, settings: Settings
) -> Run:
    """Its person doesn't want to wait, or it was missed. The caller holds its lock, starts the run and commits."""
    if follow_up.requester_id != user_id:
        raise Forbidden(ONLY_ITS_PERSON)
    if follow_up.status not in ("waiting", "missed"):
        raise Conflict(NOT_WAITING)
    if problem := await _cant(db, follow_up) or await _over_budget(db, follow_up, now):
        raise Conflict(problem)
    return await _start(db, follow_up, now=now, settings=settings)


async def _cant(db: AsyncSession, follow_up: FollowUp) -> str | None:
    """Why it can't run at all any more, or None."""
    person = await db.scalar(
        select(Membership.user_id).where(
            Membership.org_id == follow_up.org_id,
            Membership.user_id == follow_up.requester_id,
            _takes_part(follow_up.thread_id, "user", follow_up.requester_id),
        )
    )
    if person is None:
        return PERSON_LEFT
    thread = await db.get(Thread, follow_up.thread_id)
    assert thread is not None  # it goes with its chat
    if thread.kind == "group" and not await db.scalar(
        select(_takes_part(follow_up.thread_id, "bot", follow_up.bot_id))
    ):
        return BOT_LEFT
    on = select(
        exists().where(
            BotTool.bot_id == follow_up.bot_id, BotTool.plugin_id == FOLLOW_UPS_PLUGIN_ID, BotTool.enabled.is_(True)
        )
    )
    return None if await db.scalar(on) else SWITCHED_OFF


def _takes_part(thread_id: uuid.UUID, kind: str, participant_id: uuid.UUID) -> ColumnElement[bool]:
    return exists().where(
        ThreadParticipant.thread_id == thread_id,
        ThreadParticipant.participant_type == kind,
        ThreadParticipant.participant_id == participant_id,
    )


async def _over_budget(db: AsyncSession, follow_up: FollowUp, now: datetime) -> str | None:
    return await usage_service.budget_stop(
        db, org_id=follow_up.org_id, bot_id=follow_up.bot_id, estimate_usd=0.0, now=now
    )


async def _start(db: AsyncSession, follow_up: FollowUp, *, now: datetime, settings: Settings) -> Run:
    thread = await db.get(Thread, follow_up.thread_id)
    assert thread is not None  # it goes with its chat
    follow_up.status, follow_up.reason = "came_back", None
    follow_up.times += 1
    follow_up.came_back_at = now
    await db.flush()
    chain = await chain_of(db, follow_up)
    trigger = Message(
        org_id=thread.org_id,
        thread_id=thread.id,
        author_type="system",
        author_id=None,
        parts=[
            thread_service.text_part(f"Follow-up: {follow_up.title}"),
            {
                "type": run_service.FOLLOW_UP_RUN_PART,
                "followUpId": str(follow_up.id),
                "title": follow_up.title,
                "instructions": follow_up.instructions,
                "standing": _standing(follow_up, chain, now),
            },
        ],
        status="complete",
    )
    db.add(trigger)
    await db.flush()
    run = run_service.queued_run(
        thread, bot_id=follow_up.bot_id, trigger=trigger, settings=settings, requester_id=follow_up.requester_id
    )
    # Never looser, cleaner or more private than the run that set it.
    run.security_level = follow_up.security_level
    run.tainted, run.has_read = follow_up.tainted, follow_up.has_read
    run.follow_up_id = follow_up.id
    db.add(run)
    await db.flush()
    follow_up.run_id = run.id
    changed(db, follow_up)
    await _posted(db, trigger, thread, run.id)
    return run


def _standing(follow_up: FollowUp, chain: Chain, now: datetime) -> str:
    """Where the chain is, for the bot: how often it may still come back, or that this is the last time."""
    zone = time_zone(follow_up.timezone) or ZoneInfo("UTC")
    if chain.is_over(now):
        return (
            "This is the last time you come back for this by yourself, so don't set another follow-up for it. Say how "
            "things stand now, and that you've stopped checking unless they ask you to go on."
        )
    often = f"You may set {chain.left} more for this" + (
        f", until {in_words(chain.until, zone)}." if chain.until else "."
    )
    return (
        f"To come back once more, set another follow-up before you answer. {often} If you checked and there's nothing "
        "worth telling anyone, set it with nothing_new: then no message is posted."
    )


async def _posted(db: AsyncSession, message: Message, thread: Thread, run_id: uuid.UUID | None) -> None:
    await db.flush()
    thread.last_message_at = message.created_at
    out = thread_service.message_out(message).model_dump(mode="json", by_alias=True)
    add_event(db, org_id=thread.org_id, thread_id=thread.id, run_id=run_id, kind="message_saved", data={"message": out})


# What the chat shows


async def show_card(db: AsyncSession, follow_up: FollowUp) -> None:
    """Its card in a line of BotDesk's own: when no reply of the bot carries it, or it has news of its own."""
    thread = await db.get(Thread, follow_up.thread_id)
    assert thread is not None  # it goes with its chat
    message = Message(
        org_id=thread.org_id,
        thread_id=thread.id,
        author_type="system",
        author_id=None,
        parts=[
            thread_service.text_part(f"Follow-up: {follow_up.title}"),
            tool_execution_service.follow_up_part(follow_up.id),
        ],
        status="complete",
    )
    db.add(message)
    await _posted(db, message, thread, None)


async def show_unanswered(db: AsyncSession, run_id: uuid.UUID) -> None:
    """A run that failed or was stopped wrote no reply, so what it had set would wait unseen: its cards are shown
    by themselves. The caller commits."""
    unseen = await db.scalars(
        select(FollowUp)
        .join(Run, Run.id == FollowUp.set_by_run_id)
        .where(FollowUp.set_by_run_id == run_id, FollowUp.status == "waiting", FollowUp.times == 0)
        .where(Run.reply_message_id.is_(None))
        .order_by(FollowUp.created_at)
    )
    for follow_up in list(unseen):
        await show_card(db, follow_up)


async def end_quietly(db: AsyncSession, run_id: uuid.UUID) -> uuid.UUID | None:
    """The run found nothing new: the line that started it goes, as if nobody had looked. Returns that message.
    The caller commits."""
    run = await db.get(Run, run_id)
    assert run is not None
    await lock_chat(db, run.thread_id)  # before its rows, as a follow-up that comes due here does
    trigger_id = run.trigger_message_id
    if trigger_id is None:
        return None
    await db.execute(update(Run).where(Run.trigger_message_id == trigger_id).values(trigger_message_id=None))
    await db.execute(delete(Message).where(Message.id == trigger_id, Message.author_type == "system"))
    newest = select(func.max(Message.created_at)).where(Message.thread_id == run.thread_id).scalar_subquery()
    await db.execute(
        update(Thread)
        .where(Thread.id == run.thread_id)
        .values(last_message_at=func.coalesce(newest, Thread.created_at))
    )
    return trigger_id
