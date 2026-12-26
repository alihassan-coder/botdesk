"""Who a phone notification goes to, and what it says (Web Push, ADR 0048).

Two jobs. `tell_people` (one per thing that happened) picks the people, marks each as told in the same
transaction that queues their devices' messages, so nobody is told twice. `send_push` (one per device) puts
the words together from what is true at that moment: an approval someone decided meanwhile isn't sent.

What's told, each once: an approval waiting for this person, to whoever a reminder email would go to; a run
that stopped for a person to check, or failed; a routine's run or a long job that finished. Not when they're
using BotDesk right now, on any device: what still waits is looked at again until they've gone, the rest once
(they may just have closed the laptop). Not what they already read in the chat.

**On a lock screen anyone can read it.** So never a message, a summary, an argument, an error, or a name
something outside BotDesk chose: the bot's name, the kind of action, and the group's name.

Callers own the transaction.
"""

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Literal, cast, get_args

from botdesk_plugin_sdk import show_hidden
from sqlalchemy import and_, delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import as_utc
from src.jobs.queue import Job, JsonArgs
from src.models import (
    Approval,
    Bot,
    Membership,
    Organization,
    PushNotice,
    PushSettings,
    PushSubscription,
    Run,
    Session,
    Thread,
    ThreadParticipant,
    ToolExecution,
)
from src.models.desktop import LOCAL_TOOL_PREFIX
from src.models.follow_up import FollowUp
from src.models.routine import RoutineRun
from src.plugins.registry import ToolRegistry
from src.services import approval_service, channel_service, push_service
from src.services.push_sender import PushMessage

# attention: a tool may have half run, a person has to check. failed: it ended without finishing.
NoticeKind = Literal["approval", "finished", "attention", "failed"]

# `RunManager.tell`: queue the telling in the caller's transaction (what it's about, its organization).
Tell = Callable[[AsyncSession, NoticeKind, uuid.UUID, uuid.UUID], Awaitable[None]]

TELL_PEOPLE = "tell_people"
SEND_PUSH = "send_push"
# Someone is using BotDesk now: is it still news once they've gone? Longer than `LOOKING`, so a closed laptop counts.
LOOK_AGAIN = push_service.LOOKING + timedelta(seconds=15)
RETRY_AFTER = (timedelta(seconds=30), timedelta(minutes=2), timedelta(minutes=10), timedelta(hours=1))
LONG_JOB = timedelta(minutes=3)
# A routine every ten minutes, or a bot whose AI is down, is one thing: once an hour is enough.
SAME_AGAIN = timedelta(hours=1)
KEPT = timedelta(days=30)  # how long "already told" is remembered
NAME_LENGTH = 60


def tell_job(kind: NoticeKind, subject_id: uuid.UUID) -> Job:
    return Job(TELL_PEOPLE, {"kind": kind, "subject_id": str(subject_id)}, queueing_lock=f"tell:{kind}:{subject_id}")


def tell_again(kind: str, subject_id: str, now: datetime) -> Job:
    job = tell_job(cast("NoticeKind", kind), uuid.UUID(subject_id))
    return replace(job, args={**job.args, "again": True}, run_at=now + LOOK_AGAIN)


def send_job(notice_id: uuid.UUID, device_id: uuid.UUID, user_id: uuid.UUID, attempt: int = 0) -> Job:
    """One at a time for each person (`lock`): their slow addresses can't take every place a worker has."""
    args: JsonArgs = {
        "notice_id": str(notice_id),
        "device_id": str(device_id),
        "user_id": str(user_id),
        "attempt": attempt,
    }
    return Job(SEND_PUSH, args, lock=f"push:{user_id}")


def send_later(job: Job, run_at: datetime) -> Job:
    """A job that waits for its time with a lock holds up all behind it. So this has none, and joins the
    person's line when it's due."""
    return replace(job, args={**job.args, "joins_line": True}, lock=None, run_at=run_at)


@dataclass(frozen=True)
class Thing:
    """Something that happened, as it stands now."""

    kind: NoticeKind
    org_id: uuid.UUID
    thread_id: uuid.UUID
    bot_id: uuid.UUID
    people: frozenset[uuid.UUID]  # who to tell
    tag: str
    waits: bool = False  # it needs an answer: worth telling once they stop looking
    approval: Approval | None = None
    routine: bool = False
    follow_up: bool = False
    stopped_early: bool = False  # at its limit, with what it had: Continue goes on

    def wanted(self, settings: PushSettings) -> bool:
        match self.kind:
            case "approval":
                return settings.approvals
            case "finished" if not self.stopped_early:
                return settings.finished
            case _:
                return settings.stuck


async def find(db: AsyncSession, kind: NoticeKind, subject_id: uuid.UUID, now: datetime) -> Thing | None:
    """None when there's nothing (more) to tell: decided, answered, read, or never worth it."""
    if kind == "approval":
        return await _approval(db, subject_id, now)
    if kind == "attention":
        return await _needs_a_check(db, subject_id)
    run = await db.get(Run, subject_id, populate_existing=True)
    return await _ended(db, run, kind) if run else None


async def _approval(db: AsyncSession, approval_id: uuid.UUID, now: datetime) -> Thing | None:
    approval = await db.get(Approval, approval_id, populate_existing=True)
    if approval is None or approval.status != "pending" or as_utc(approval.expires_at) <= now:
        return None
    return Thing(
        kind="approval",
        org_id=approval.org_id,
        thread_id=approval.thread_id,
        bot_id=approval.bot_id,
        people=frozenset(person.id for person in await approval_service.who_decides(db, approval)),
        tag=f"approval:{approval.id}",
        waits=True,
        approval=approval,
    )


async def _needs_a_check(db: AsyncSession, call_id: uuid.UUID) -> Thing | None:
    """The call that may have half run, and not its run: the same run can get stuck again on another one."""
    call = await db.get(ToolExecution, call_id, populate_existing=True)
    run = await db.get(Run, call.run_id, populate_existing=True) if call and call.status == "started" else None
    if call is None or run is None or run.status != "needs_attention":
        return None
    people = await _in_the_chat(db, run)
    if owner := await approval_service.accounts_owner(db, call.connection_id):
        people &= {owner}
    elif run.requester_id in people:
        people &= {run.requester_id}
    return Thing(
        kind="attention",
        org_id=run.org_id,
        thread_id=run.thread_id,
        bot_id=run.bot_id,
        people=frozenset(people),
        tag=f"run:{run.id}",
        waits=True,
    )


async def _ended(db: AsyncSession, run: Run, kind: NoticeKind) -> Thing | None:
    """A finished or failed run, for the person it worked for. Not a teammate's part of a bigger job: the job
    itself says how it ended."""
    wanted_status = "succeeded" if kind == "finished" else "failed"
    if run.status != wanted_status or run.parent_run_id is not None or run.finished_at is None:
        return None
    if kind == "finished" and run.quiet:  # it came back and found nothing new (ADR 0054)
        return None
    routine_id = await db.scalar(select(RoutineRun.routine_id).where(RoutineRun.run_id == run.id))
    stopped_early = kind == "finished" and run.error_code == "limit"
    quick = run.finished_at - as_utc(run.created_at) < LONG_JOB
    if kind == "finished" and quick and not stopped_early and routine_id is None and run.follow_up_id is None:
        return None
    people = await _in_the_chat(db, run, not_read_since=run.finished_at) & {run.requester_id}
    if not people:
        return None
    chain_id = await db.scalar(select(FollowUp.chain_id).where(FollowUp.id == run.follow_up_id))
    subject = f"routine:{routine_id}" if routine_id else f"follow-up:{chain_id}" if chain_id else f"run:{run.id}"
    return Thing(
        kind=kind,
        org_id=run.org_id,
        thread_id=run.thread_id,
        bot_id=run.bot_id,
        people=frozenset(people),
        tag=subject if kind == "finished" else f"failed:{run.bot_id}",
        routine=routine_id is not None,
        follow_up=run.follow_up_id is not None,
        stopped_early=stopped_early,
    )


async def _in_the_chat(db: AsyncSession, run: Run, *, not_read_since: datetime | None = None) -> set[uuid.UUID]:
    """The people who can open this run's chat."""
    query = (
        select(Membership.user_id)
        .join(
            ThreadParticipant,
            and_(
                ThreadParticipant.participant_id == Membership.user_id,
                ThreadParticipant.participant_type == "user",
                ThreadParticipant.thread_id == run.thread_id,
            ),
        )
        .where(Membership.org_id == run.org_id)
    )
    if not_read_since is not None:
        query = query.where(ThreadParticipant.last_read_at < not_read_since)
    return set(await db.scalars(query))


# Telling


@dataclass(frozen=True)
class Told:
    to_send: list[Job]
    look_again: bool = False  # someone it's for is using BotDesk now


async def tell(db: AsyncSession, kind: str, subject_id: uuid.UUID, *, now: datetime, again: bool = False) -> Told:
    """Mark who is told now, and the jobs that send it to their devices. The caller defers those in this
    transaction, so both happen or neither. `again`: this is a second look, or a later one."""
    if kind not in get_args(NoticeKind):  # from a newer version, still in the queue after going back
        return Told([])
    thing = await find(db, cast("NoticeKind", kind), subject_id, now)
    if thing is None or not thing.people:
        return Told([])
    devices = await _devices_of(db, thing.people, now)
    wants = await push_service.settings_of(db, list(devices))
    people = [user_id for user_id in devices if thing.wanted(wants[user_id])]
    looking = await push_service.looking_now(db, people, now) if people else set()
    to_send = []
    for user_id in people:
        if user_id in looking or await _just_told(db, user_id, thing, now):
            continue
        if await channel_service.is_in_slack(db, thing.thread_id, user_id):  # it buzzes there already
            continue
        notice_id = await _mark_told(db, user_id, thing, subject_id, now)
        if notice_id is not None:
            to_send += [send_job(notice_id, device_id, user_id) for device_id in devices[user_id]]
    return Told(to_send, look_again=bool(looking) and (thing.waits or not again))


async def _devices_of(
    db: AsyncSession, people: frozenset[uuid.UUID], now: datetime
) -> dict[uuid.UUID, list[uuid.UUID]]:
    rows = await db.execute(
        select(PushSubscription.user_id, PushSubscription.id)
        .join(Session, Session.id == PushSubscription.session_id)
        .where(PushSubscription.user_id.in_(people), Session.expires_at > now)
        .order_by(PushSubscription.created_at)
    )
    devices: dict[uuid.UUID, list[uuid.UUID]] = {}
    for user_id, device_id in rows:
        devices.setdefault(user_id, []).append(device_id)
    return devices


async def _just_told(db: AsyncSession, user_id: uuid.UUID, thing: Thing, now: datetime) -> bool:
    query = select(PushNotice.id).where(
        PushNotice.user_id == user_id, PushNotice.tag == thing.tag, PushNotice.created_at > now - SAME_AGAIN
    )
    return not thing.waits and await db.scalar(query.limit(1)) is not None


async def _mark_told(
    db: AsyncSession, user_id: uuid.UUID, thing: Thing, subject_id: uuid.UUID, now: datetime
) -> uuid.UUID | None:
    """None when they were told before. The database decides: two workers can ask at the same moment."""
    notice = PushNotice(
        id=uuid.uuid4(), user_id=user_id, kind=thing.kind, subject_id=subject_id, tag=thing.tag, created_at=now
    )
    already = select(PushNotice.id).where(
        PushNotice.user_id == user_id, PushNotice.kind == thing.kind, PushNotice.subject_id == subject_id
    )
    if await db.scalar(already) is not None:
        return None
    try:
        async with db.begin_nested():
            db.add(notice)
    except IntegrityError:
        return None
    return notice.id


async def prune(db: AsyncSession, now: datetime) -> None:
    await db.execute(delete(PushNotice).where(PushNotice.created_at < now - KEPT))


# Sending


@dataclass(frozen=True)
class Ready:
    device: PushSubscription
    message: PushMessage


async def ready(
    db: AsyncSession, *, notice_id: uuid.UUID, device_id: uuid.UUID, registry: ToolRegistry, now: datetime
) -> Ready | None:
    """What to send, or None when it's no longer worth it (or the device signed out)."""
    notice = await db.get(PushNotice, notice_id)
    device = await db.scalar(
        select(PushSubscription)
        .join(Session, Session.id == PushSubscription.session_id)
        .where(PushSubscription.id == device_id, Session.expires_at > now)
    )
    if notice is None or device is None or device.user_id != notice.user_id:
        return None
    thing = await find(db, cast("NoticeKind", notice.kind), notice.subject_id, now)
    if thing is None or notice.user_id not in thing.people:
        return None
    return Ready(device, await _words(db, thing, notice, registry, now))


async def _words(
    db: AsyncSession, thing: Thing, notice: PushNotice, registry: ToolRegistry, now: datetime
) -> PushMessage:
    bot = _plain(await db.scalar(select(Bot.name).where(Bot.id == thing.bot_id)) or "A bot")
    where = await _where(db, thing, notice.user_id)
    chat = f"/chat/{thing.thread_id}?org={thing.org_id}"
    match thing.kind:
        case "approval" if thing.approval is not None:
            lasts = min(as_utc(thing.approval.expires_at) - now, PushMessage.lasts)
            return PushMessage(
                title=f"{bot} needs your yes",
                body=" · ".join([_action(thing.approval, registry), *where]),
                path=f"/approvals/{thing.approval.id}?org={thing.org_id}",
                tag=thing.tag,
                urgent=True,
                lasts=lasts,
            )
        case "attention":
            title, said = f"{bot} is stuck", "It can't tell whether an action went through. Have a look"
        case "failed":
            title, said = f"{bot} couldn't finish", "See what happened and what you can do"
        case _ if thing.stopped_early:
            title, said = f"{bot} stopped early", "It reached its limit. Press Continue and it goes on"
        case _ if thing.follow_up:
            title, said = f"{bot} came back", "It looked into it again, as it said it would"
        case _:
            title, said = f"{bot} is done", "Your routine has finished" if thing.routine else "Your job has finished"
    return PushMessage(title=title, body=" · ".join([said, *where]), path=chat, tag=thing.tag)


def _action(approval: Approval, registry: ToolRegistry) -> str:
    """The kind of action, in our own words: a tool's title when it's one of ours. What a local agent or an
    outside server calls its own could say anything."""
    if approval.tool_name.startswith(LOCAL_TOOL_PREFIX):
        return "Do something on your computer"
    tool = registry.get(approval.tool_name)
    return tool.spec.title if tool else "Use one of your connected apps"


async def _where(db: AsyncSession, thing: Thing, user_id: uuid.UUID) -> list[str]:
    """The group it's about, and the organization for someone who is in several."""
    where = []
    thread = await db.get(Thread, thing.thread_id)
    if thread is not None and thread.kind == "group":
        where.append(_plain(thread.title))
    if (await db.scalar(select(func.count()).where(Membership.user_id == user_id)) or 0) > 1:
        org = await db.get(Organization, thing.org_id)
        where.append(_plain(org.name if org else ""))
    return [name for name in where if name]


def _plain(name: str) -> str:
    """A name people typed, on one line, short, with nothing hidden in it."""
    line = " ".join(show_hidden(name).split())
    return line if len(line) <= NAME_LENGTH else f"{line[: NAME_LENGTH - 1].rstrip()}…"


def hello() -> PushMessage:
    """What someone who just switched it on (or tries it) sees."""
    return PushMessage(
        title="This is BotDesk",
        body="Bots will ask for your yes here, and say when a long job is done",
        path="/settings/notifications",
        tag="hello",
        urgent=True,
        lasts=timedelta(minutes=10),
    )
