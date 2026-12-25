"""The Follow-ups plugin's `FollowUpAccess` (ADR 0054): what the `follow-ups.` tools do for a bot.

Setting one says no with what to do instead: too soon, too far ahead, too many waiting, a chain at its end, or a
task a teammate handed over (whoever handed it over decides what comes next). A call made again after a crash finds
what it had set (`FollowUp.set_key`)."""

import uuid
from collections.abc import Callable
from datetime import datetime
from zoneinfo import ZoneInfo

from botdesk_plugin_sdk import NotDone, Retry, ToolContext, ToolResult
from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.database import utcnow
from src.core.time_zones import time_zone
from src.models import Run, Task
from src.models.follow_up import FollowUp
from src.plugins.follow_ups import SetArgs
from src.plugins.registry import ToolRegistry
from src.runtime.event_bus import EventBus
from src.runtime.policy import STAYS_INSIDE
from src.services import follow_up_service, run_service
from src.services.follow_up_service import MAX_IN_CHAT, MAX_PER_BOT, Chain, most_times
from src.services.follow_up_when import BadTime, When, end_of, in_words
from src.services.run_event_service import lock_chat
from src.services.tool_execution_service import declared_risks

NO_PERSON = "Nobody asked for this work, so there's nobody to come back for. Say what's left in your answer."
IS_A_TASK = (
    "You're doing a task for a teammate, whose answer it becomes. Say in your result what should be followed up and "
    "when: they can set it."
)
LAST_TIME = (
    "This was the last time you could come back for this by yourself. Tell people how things stand, and that you've "
    "stopped unless they ask you to go on."
)
AFTER_THE_END = "That's after the end of this: {until}. Set it before then, or finish now and say how things stand."
CHAT_FULL = f"{MAX_IN_CHAT} follow-ups are waiting in this chat already, the most there can be."
BOT_FULL = f"You have {MAX_PER_BOT} follow-ups waiting already, the most a bot can have."
MAKE_ROOM = "Put this into one of yours: cancel it (follow-ups list shows them) and set a new one that does both."
SOMEBODY_ASKED = (
    "nothing_new is only for a check you came back for by yourself. Somebody asked you something here: set it "
    "without nothing_new and answer them."
)
PEOPLE_SHOULD_KNOW = "You did something here that people should know about: set it without nothing_new, and say what."
QUIET = "Set. No message is posted: you're done here, so don't write an answer."
SET = "Set. Tell people when you'll be back. Promise nothing you haven't set."
NOT_YOURS = "You have no follow-up with this id waiting in this chat. follow-ups list shows yours."
LEFT_OUT = "(You set it after reading outside content, so its words are left out here.)"


class FollowUpTools:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        registry: Callable[[], ToolRegistry],
        bus: EventBus,
        *,
        now: Callable[[], datetime] = utcnow,
    ) -> None:
        self._sessionmaker = sessionmaker
        self._registry = registry
        self._bus = bus
        self.now = now  # tests set the clock

    async def set(self, ctx: ToolContext, *, args: SetArgs) -> ToolResult:
        async with self._sessionmaker() as db:
            run = await self._run(db, ctx)
            before = await db.scalar(select(FollowUp).where(FollowUp.set_key == ctx.idempotency_key))
            if before is not None:  # a crash cut the answer off, not the work
                return _answer(before, _zone(before.timezone), quiet=run.quiet)
            if run.requester_id is None:
                raise NotDone(NO_PERSON, retry=Retry.never())
            if await db.scalar(select(exists().where(Task.child_run_id == run.id))):
                raise NotDone(IS_A_TASK, retry=Retry.never())
            zone = _zone(await run_service.time_zone_of(db, run.id))
            now = self.now()
            due, until = _times(args, now, zone)
            came_from = await follow_up_service.behind(db, run)
            chain = await follow_up_service.chain_of(db, came_from) if came_from else None
            if chain is not None:
                until = min(until or chain.until, chain.until) if chain.until else None
                if chain.is_over(now):
                    raise NotDone(LAST_TIME, retry=Retry.never())
            if until is not None and due > until:
                raise NotDone(
                    AFTER_THE_END.format(until=in_words(until, zone)), retry=Retry.other_arguments("at", "until")
                )
            level = await run_service.bot_now(db, run.id)
            assert level is not None  # the bot is making this call
            if args.nothing_new:
                follow_up = await self._check_again(db, run)
            else:
                await self._require_room(db, run)
                follow_up = FollowUp(
                    id=uuid.uuid4(),
                    org_id=run.org_id,
                    thread_id=run.thread_id,
                    bot_id=run.bot_id,
                    requester_id=run.requester_id,
                    timezone=zone.key,
                    set_by_run_id=run.id,
                    asked_in_run_id=chain.asked_in_run_id if chain else run.id,
                    most_times=chain.most if chain else most_times(until=until, tainted=run.tainted),
                    created_at=now,
                    tainted=False,
                    has_read=False,
                )
                follow_up.chain_id = chain.id if chain else follow_up.id
            follow_up.title, follow_up.instructions = " ".join(args.title.split()), args.what.strip()
            follow_up.due_at, follow_up.until, follow_up.status = due, until, "waiting"
            follow_up.tainted = follow_up.tainted or run.tainted
            follow_up.has_read = follow_up.has_read or run.has_read
            follow_up.security_level = level.security_level
            follow_up.set_key = ctx.idempotency_key
            run.quiet = args.nothing_new
            db.add(follow_up)
            await db.flush()
            after = await follow_up_service.chain_of(db, follow_up)
            follow_up_service.changed(db, follow_up)
            await db.commit()
            answer = _answer(follow_up, zone, quiet=args.nothing_new, chain=after)
            thread_id = follow_up.thread_id
        self._bus.announce(thread_id)
        return answer

    async def list(self, ctx: ToolContext) -> ToolResult:
        async with self._sessionmaker() as db:
            run = await self._run(db, ctx)
            waiting = await follow_up_service.waiting_of(db, thread_id=run.thread_id, bot_id=run.bot_id)
            return {"waiting": [_listed(one, words=run.tainted or not one.tainted) for one in waiting]}

    async def cancel(self, ctx: ToolContext, *, follow_up_id: str) -> ToolResult:
        async with self._sessionmaker() as db:
            run = await self._run(db, ctx)
            waiting = await follow_up_service.waiting_of(db, thread_id=run.thread_id, bot_id=run.bot_id)
            follow_up = next((one for one in waiting if str(one.id) == follow_up_id.strip()), None)
            if follow_up is None:
                raise NotDone(NOT_YOURS, retry=Retry.other_arguments("id"))
            follow_up_service.cancel(db, follow_up)
            thread_id = follow_up.thread_id
            await db.commit()
        self._bus.announce(thread_id)
        return {"cancelled": follow_up_id.strip()}

    async def _run(self, db: AsyncSession, ctx: ToolContext) -> Run:
        """The run making the call, with its chat locked, so two bots there can't both take the last place. The run's
        row first: a computer that reports on its turn takes the two in that order too."""
        run = await db.scalar(select(Run).where(Run.id == ctx.run_id).with_for_update(key_share=True))
        if run is None or run.org_id != ctx.org_id:
            raise NotDone("This run is gone.", retry=Retry.never())
        await lock_chat(db, run.thread_id)
        return run

    async def _require_room(self, db: AsyncSession, run: Run) -> None:
        if await follow_up_service.count_waiting(db, FollowUp.thread_id == run.thread_id) >= MAX_IN_CHAT:
            raise NotDone(f"{CHAT_FULL} {MAKE_ROOM}", retry=Retry.never())
        if await follow_up_service.count_waiting(db, FollowUp.bot_id == run.bot_id) >= MAX_PER_BOT:
            raise NotDone(f"{BOT_FULL} {MAKE_ROOM}", retry=Retry.never())

    async def _check_again(self, db: AsyncSession, run: Run) -> FollowUp:
        """The follow-up this run came back for, to move on in place of a new one."""
        if run.follow_up_id is None or run.parent_run_id is not None or await somebody_wrote(db, run.id):
            raise NotDone(SOMEBODY_ASKED, retry=Retry.other_arguments("nothing_new"))
        if await did_something(db, run.id, self._registry()):
            raise NotDone(PEOPLE_SHOULD_KNOW, retry=Retry.other_arguments("nothing_new"))
        follow_up = await db.get(FollowUp, run.follow_up_id, with_for_update=True)
        if follow_up is None or follow_up.status != "came_back":  # it set the next one already, in this run
            raise NotDone("You've set the next check already. You're done here.", retry=Retry.never())
        follow_up.quiet_times += 1
        return follow_up


async def did_something(db: AsyncSession, run_id: uuid.UUID, registry: ToolRegistry) -> bool:
    """Whether the run changed anything outside BotDesk, or may have: then it can't end without a word."""
    done = await declared_risks(db, run_id, registry, statuses=("started", "succeeded", "unknown"))
    return any(risk not in STAYS_INSIDE for risk in done)


async def somebody_wrote(db: AsyncSession, run_id: uuid.UUID) -> bool:
    """Whether the run took a message sent while it worked (ADR 0022): then its answer is the only one there'll be."""
    return bool(await db.scalar(select(exists().where(Run.taken_by_run_id == run_id))))


def _zone(name: str | None) -> ZoneInfo:
    return time_zone(name) or ZoneInfo("UTC")


def _times(args: SetArgs, now: datetime, zone: ZoneInfo) -> tuple[datetime, datetime | None]:
    when = When(at=args.at, in_minutes=args.in_minutes, in_hours=args.in_hours, in_days=args.in_days)
    try:
        return when.due(now, zone), end_of(args.until, now, zone) if args.until else None
    except BadTime as wrong:
        raise NotDone(str(wrong), retry=Retry.other_arguments(*wrong.arguments)) from None


def _answer(follow_up: FollowUp, zone: ZoneInfo, *, quiet: bool, chain: Chain | None = None) -> ToolResult:
    answer: ToolResult = {
        "id": str(follow_up.id),
        "you_come_back": in_words(follow_up.due_at, zone),
        "note": QUIET if quiet else SET,
    }
    if chain is not None and not quiet:
        answer["after_that"] = (
            "That's the last time for this."
            if chain.left == 0
            else f"You may set {chain.left} more for this, "
            + (f"until {in_words(chain.until, zone)}." if chain.until else "one after the other.")
        )
    return answer


def _listed(follow_up: FollowUp, *, words: bool) -> ToolResult:
    zone = _zone(follow_up.timezone)
    return {
        "id": str(follow_up.id),
        "due": in_words(follow_up.due_at, zone),
        **({"title": follow_up.title, "what": follow_up.instructions} if words else {"title": LEFT_OUT}),
        **({"until": in_words(follow_up.until, zone)} if follow_up.until else {}),
    }
