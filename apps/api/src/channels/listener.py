"""Keeps a line open to Slack for every organization's app, where runs are executed (ADR 0063). An organization without
Slack costs nothing but one look at the apps every ten minutes.

What comes down a line goes through the door (`inbox`), and is confirmed once it returned. After a gap, and every ten
minutes for conversations used in the last day, the listener asks Slack for what it may have missed. What it has seen
already it knows by itself, so while nobody writes the database isn't touched.

**Nothing missed is dropped.** What has to be read stands in a list, new messages before old threads, and goes off it
when it was read and saved. Slack allows about fifty looks a minute: when it says so, the listener waits as long as it's
told and goes on at the same place. What still couldn't be read stays on the list for the next round, and until the
list is empty "heard up to" stays where it was, so that a restart begins there again.

**In the order it was written.** A reply that comes down the line for a thread on that list waits until the thread was
read: a bot would answer it without what was missed before it.

**Nothing is answered twice.** While another server holds the same keys, Slack gives each message to one of the two.
What this one didn't get, the other one answers, so it isn't passed on from reading back."""

import asyncio
import contextlib
import itertools
import logging
import uuid
from collections import OrderedDict
from collections.abc import Coroutine
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.channels.base import (
    Address,
    Channel,
    ChannelError,
    Door,
    Envelope,
    Gone,
    Incoming,
    Pressed,
    Refused,
    Said,
    Wait,
)
from src.channels.slack.socket import Delivery, Hello, SlackLine
from src.core.database import as_utc, utcnow
from src.core.errors import kind_of
from src.core.secrets import SecretUnreadable
from src.core.tasks import until_ended
from src.models import ChannelAccount, ChannelApp, ChannelChat
from src.runtime.runner import RunManager
from src.services import channel_service

logger = logging.getLogger(__name__)

READ_BACK_EVERY = 600.0  # seconds
OVERLAP = timedelta(minutes=15)  # read back from this long before the last time everything was fine
FURTHEST = timedelta(days=29)  # but no further: what we got then is remembered for 30 days (`outbox.UPDATES_KEPT`)
THREADS_FROM = timedelta(days=7)  # after a gap, replies are looked for in threads used that long before it
RECENT = timedelta(days=1)
TRIES = 5  # to read one place, before it's left for the next round
TRY_AGAIN = 5.0  # seconds
LOOK_AGAIN = 180.0  # seconds, before saying that somebody else holds the same keys: a restart overlaps too
SAVED_EVERY = timedelta(minutes=1)  # `last_heard_at`, while something comes in
SAVED_WHEN_QUIET = timedelta(hours=1)
REMEMBERED = 5_000
LOOK_EVERY = 600.0  # at the apps, when nobody said that one changed
START_AGAIN = 60.0
HELD_FOR = 2.0  # seconds a reply keeps the line waiting for its thread. Slack brings it again after three

_sleep = asyncio.sleep  # tests let time pass by themselves


class HeldBack(Exception):
    """A reply that waits for its thread. It isn't saved yet, so Slack mustn't hear "got it"."""


@dataclass
class Held:
    envelope: Envelope
    saved: asyncio.Event = field(default_factory=asyncio.Event)


class Listener:
    def __init__(self, runs: RunManager, door: Door) -> None:
        self._runs = runs
        self._door = door
        self._kept: dict[uuid.UUID, AppLine] = {}

    async def run(self) -> None:
        """Until it's cancelled. Looks at the organizations' apps now, again when one changed, and every ten minutes in
        case nobody said so."""
        changed = self._runs.channels.changed
        try:
            while True:
                changed.clear()
                wait = LOOK_EVERY
                try:
                    await self._look()
                except Exception as error:
                    logger.warning("Slack's apps couldn't be read (%s)", type(error).__name__)
                    wait = START_AGAIN
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(changed.wait(), wait)
        finally:
            await asyncio.gather(*(line.stop() for line in self._kept.values()))

    async def _look(self) -> None:
        async with self._runs.sessionmaker() as db:
            apps = {
                app.id: app
                for app in await db.scalars(select(ChannelApp).where(ChannelApp.kind == channel_service.SLACK))
            }
        self._runs.channels.looked(in_use=bool(apps))
        for app_id, line in list(self._kept.items()):  # old ones close first: an old key must stop working at once
            app = apps.get(app_id)
            if app is None or app.keys_version != line.version or (line.ended and app.state == "on"):
                await line.stop()
                del self._kept[app_id]
            elif app.state != "on" and not line.tries:  # it broke meanwhile: quiet until somebody does something
                await line.stop()
        for app_id, app in apps.items():
            if app_id not in self._kept:  # one that was broken is tried once: Slack may have been wrong
                line = AppLine(self._runs, self._door, app)
                self._kept[app_id] = line
                line.start()


class AppLine:
    """One organization's app."""

    def __init__(self, runs: RunManager, door: Door, app: ChannelApp) -> None:
        self.version = app.keys_version
        self._runs, self._door = runs, door
        self._app_id, self._about = app.id, dict(app.about)
        self.tries = app.state != "on"  # it was broken: does it work now?
        self._shared_since = as_utc(app.shared_since) if app.shared_since else None
        self._shared_before: tuple[datetime, datetime] | None = None  # the last time that's over
        self._heard = as_utc(app.last_heard_at) if app.last_heard_at else utcnow()
        self._saved_at: datetime | None = None  # when how far we heard was last saved
        self._asked_at: datetime | None = None  # when the app was last looked at
        self._latest: Hello | None = None
        self._seen: OrderedDict[tuple[str, str], None] = OrderedDict()
        self._recent: dict[Address, datetime] = {}  # conversations and threads → last used
        self._after_a_gap = True  # every connected member's conversation has to be read, not only recent ones
        # Still to be read, or something in it wasn't saved. The number tells whether it was put there once more while
        # it was being read.
        self._unread: dict[Address, int] = {}
        self._count = itertools.count()
        self._left: set[Address] = set()  # couldn't be read in the round that's going on
        self._held: dict[Address, dict[str, Held]] = {}  # replies waiting for their thread
        self._suspects: datetime | None = None  # since when
        self._tasks: set[asyncio.Task[None]] = set()
        self._stopping = False
        self._read_back = asyncio.Lock()
        self._task: asyncio.Task[None] | None = None
        try:
            self._keys = runs.channels.keys_of(app)
            self._channel: Channel | None = runs.channels.speak(app)
        except SecretUnreadable:
            self._channel = None

    @property
    def ended(self) -> bool:
        return self._task is not None and self._task.done()

    def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name="slack app")

    async def stop(self) -> None:
        """Returns once everything of it has ended, also when whoever stops it is cancelled meanwhile."""
        tasks = [*self._tasks, *([self._task] if self._task else [])]
        self._cancel(tasks)
        await until_ended(tasks)

    def _cancel(self, tasks: list[asyncio.Task[None]]) -> None:
        """Once: a task that's cancelled again while it closes its connection to the database leaves that behind. And
        nothing new begins from here on."""
        if not self._stopping:
            self._stopping = True
            for task in tasks:
                task.cancel()

    async def _run(self) -> None:
        if self._channel is None:
            await self._say_broken(channel_service.KEYS_UNREADABLE)
            return
        hub = self._runs.channels
        self._line = SlackLine(
            ticket=lambda: hub.slack.open_line(self._keys.app),
            handle=self._take,
            opened=self._opened,
            connect=hub.connect,
        )
        self._later(self._now_and_then())
        try:
            await self._line.run()
        except Gone:
            await self._say_broken(channel_service.REMOVED_THERE)
        except Refused:
            await self._say_broken(channel_service.LINE_REFUSED)

    async def _say_broken(self, why: str) -> None:
        async with self._runs.sessionmaker() as db:
            await channel_service.broken(db, self._app_id, why)
            await db.commit()
        self._cancel([*self._tasks])

    def _later(self, work: Coroutine[Any, Any, None]) -> None:
        if self._stopping:
            work.close()
            return
        task = asyncio.create_task(self._logged(work))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    @staticmethod
    async def _logged(work: Coroutine[Any, Any, None]) -> None:
        try:
            await work
        except asyncio.CancelledError:
            raise
        except Exception as error:
            logger.warning("Slack's listener had trouble (%s)", kind_of(error))

    # What comes in

    async def _take(self, delivery: Delivery) -> None:
        envelope = Envelope(self._app_id, delivery.kind, delivery.payload)
        found = self._what(envelope)
        if isinstance(found, Said) and self._waits_for_its_thread(found):
            await self._after_its_thread(found, envelope)
        else:
            await self._pass_on(envelope)

    def _what(self, envelope: Envelope) -> Incoming | None:
        return self._runs.channels.reads.read(
            envelope, team_id=str(self._about["team_id"]), own_user_id=str(self._about["bot_user_id"])
        )

    async def _pass_on(self, envelope: Envelope) -> None:
        found = self._what(envelope)
        try:
            await self._door.receive(envelope)
        except Exception:
            if isinstance(found, Said):
                self._to_read(Address(found.chat_id, found.thread_id))
            raise
        now = utcnow()
        if isinstance(found, Said):
            self._remember(found.chat_id, found.message_id)
            self._recent[Address(found.chat_id)] = now
            self._recent[Address(found.chat_id, found.thread_id or found.message_id)] = now
        if isinstance(found, (Said, Pressed)) and not self._behind:
            self._heard = now
        await self._note(SAVED_EVERY)

    def _waits_for_its_thread(self, said: Said) -> bool:
        """Something may have been missed in it, or it may itself be a reply to something that was missed."""
        if said.thread_id is None:
            return False
        thread, top = Address(said.chat_id, said.thread_id), Address(said.chat_id)
        if thread in self._held:
            return True
        if thread in self._left:  # just tried
            return False
        return self._after_a_gap or thread in self._unread or (top in self._unread and thread not in self._recent)

    async def _after_its_thread(self, said: Said, envelope: Envelope) -> None:
        """The thread is read next, and then this is passed on (`_let_go`). When that takes long, the line goes on
        without it: Slack brings it again, and by then it's a repeat."""
        thread = Address(said.chat_id, said.thread_id)
        held = self._held.setdefault(thread, {}).setdefault(said.message_id, Held(envelope))
        self._to_read(thread)
        self._recent[thread] = utcnow()
        if not self._read_back.locked():
            self._later(self._read_what_was_missed())
        try:
            await asyncio.wait_for(held.saved.wait(), HELD_FOR)
        except TimeoutError:
            raise HeldBack from None

    async def _let_go(self, thread: Address) -> None:
        """What waited for this thread. It was read now, or can't be: then a late order is better than no answer."""
        while waiting := self._held.get(thread):  # one that comes meanwhile is the last
            held = waiting.pop(min(waiting, key=float))
            try:
                await self._pass_on(held.envelope)
            except Exception as error:  # Slack brings it again, and it's on the list
                logger.warning("A reply that waited couldn't be saved (%s)", type(error).__name__)
            else:
                held.saved.set()
        self._held.pop(thread, None)

    def _to_read(self, place: Address) -> None:
        self._unread[place] = next(self._count)

    @property
    def _behind(self) -> bool:
        """Something from before may still be unread, so nothing that comes in now says how far we heard."""
        return self._after_a_gap or bool(self._unread) or self._read_back.locked()

    async def _note(self, every: timedelta) -> None:
        """How far we heard, and whether the app is still ours. Not more often than `every`. While something from
        before is unread only the second: the first is saved as soon as that's over."""
        now, behind = utcnow(), self._behind
        last = self._asked_at if behind else self._saved_at
        if last is not None and now - last < every:
            return
        self._asked_at = now
        if not behind:
            self._saved_at = now
        try:
            async with self._runs.sessionmaker() as db:
                version = await db.scalar(
                    update(ChannelApp)
                    .where(ChannelApp.id == self._app_id)
                    .values(last_heard_at=ChannelApp.last_heard_at if behind else self._heard)
                    .returning(ChannelApp.keys_version)
                )
                await db.commit()
        except Exception as error:  # what came in is saved: this can wait
            logger.info("Slack's listener couldn't note how far it is (%s)", type(error).__name__)
            return
        if version != self.version:
            self._runs.channels.changed.set()

    def _remember(self, chat_id: str, message_id: str) -> None:
        self._seen[(chat_id, message_id)] = None
        while len(self._seen) > REMEMBERED:
            self._seen.popitem(last=False)

    # What was missed

    def _opened(self, hello: Hello) -> None:
        if hello.after_a_gap:  # known before the first delivery comes down this line
            self._after_a_gap = True
        self._latest = hello
        self._later(self._after_opening(hello))

    async def _after_opening(self, hello: Hello) -> None:
        if self.tries or (hello.app_id and hello.app_id != self._about.get("app_id")):
            await self._works(hello.app_id)
        if self._shared_since is not None and await self._is_alone(hello) and hello is self._latest:
            await self._no_longer_shared(hello)
        await self._logged(self._read_what_was_missed())
        await self._whose_lines(hello)

    async def _works(self, app_id: str) -> None:
        async with self._runs.sessionmaker() as db:
            app = await db.get(ChannelApp, self._app_id)
            if app is None:
                return
            if self.tries:
                try:
                    await self._runs.channels.slack.whoami(self._keys.bot)
                except ChannelError:
                    return  # the line's key works, but not the one that answers
                app.state, app.last_error = "on", None
            self.tries = False
            self._about["app_id"] = app_id or self._about.get("app_id", "")
            app.about = dict(self._about)
            await db.commit()

    async def _now_and_then(self) -> None:
        while True:
            await asyncio.sleep(READ_BACK_EVERY)
            if self._line.is_open:  # if not, opening it reads what was missed meanwhile, wherever it was
                await self._logged(self._read_what_was_missed())

    async def _read_what_was_missed(self) -> None:
        """After a gap every connected member's conversation, else only what was used lately; and always what was left
        from the round before."""
        async with self._read_back:
            began = utcnow()
            since = max(self._heard - OVERLAP, began - FURTHEST)
            self._left.clear()
            if self._after_a_gap:
                await self._load_conversations()
                self._after_a_gap = False
                for place in self._recent:
                    self._to_read(place)
            for place, used in list(self._recent.items()):
                if began - used <= RECENT:
                    self._to_read(place)
                elif place not in self._unread:
                    del self._recent[place]
            # Reading puts more on the list: a message that was missed may have replies that were missed too.
            while places := self._unread.keys() - self._left:
                place = min(places, key=self._first)
                noted = self._unread[place]
                if not await self._read(place, since):
                    self._left.add(place)
                elif self._unread[place] == noted:
                    del self._unread[place]
                else:
                    continue  # it was put there again meanwhile
                await self._let_go(place)
            self._left.clear()
            if not self._unread and not self._after_a_gap:
                self._heard = began
        if not self._behind:  # after a restart in a quiet month nobody hears that we were away
            await self._note(SAVED_EVERY if self._shared_since else SAVED_WHEN_QUIET)

    def _first(self, place: Address) -> tuple[bool, bool, float]:
        """Where a reply waits, then new messages before threads, and what was used last before what's old: somebody
        may be waiting there."""
        used = self._recent.get(place)
        waits = any(place.chat_id == held.chat_id for held in self._held)
        return not waits, place.thread_id is not None, -(used.timestamp() if used else 0.0)

    async def _load_conversations(self) -> None:
        async with self._runs.sessionmaker() as db:
            for chat_id in await self._linked(db):
                self._recent.setdefault(Address(chat_id), utcnow() - RECENT)
            rows = await db.execute(
                select(ChannelChat.external_chat_id, ChannelChat.external_thread_id, ChannelChat.last_used_at).where(
                    ChannelChat.channel_app_id == self._app_id,
                    ChannelChat.external_thread_id.is_not(None),
                    ChannelChat.last_used_at > self._heard - THREADS_FROM,
                )
            )
            for chat_id, thread_id, used in rows:
                top = Address(chat_id)
                self._recent.setdefault(Address(chat_id, thread_id), as_utc(used))
                self._recent[top] = max(self._recent.get(top, as_utc(used)), as_utc(used))

    async def _linked(self, db: AsyncSession) -> list[str]:
        mine = select(ChannelAccount.external_dm_id).where(ChannelAccount.channel_app_id == self._app_id)
        return list(await db.scalars(mine))

    async def _read(self, place: Address, since: datetime) -> bool:
        """One conversation or thread, and what's new in it saved. False: it has to be read again."""
        assert self._channel is not None
        for _ in range(TRIES):
            try:
                found = await self._channel.missed(place, since)
            except Wait as wait:
                await _sleep(wait.seconds)
            except (Gone, Refused) as error:  # asking again at once changes nothing
                logger.info("Slack couldn't be read back (%s)", type(error).__name__)
                return False
            except ChannelError:
                await _sleep(TRY_AGAIN)
            else:
                return all([await self._if_new(each) for each in found])
        return False

    async def _if_new(self, envelope: Envelope) -> bool:
        """Our own messages and what we heard already end here, without the database. False: it couldn't be saved."""
        found = self._what(envelope)
        if not isinstance(found, Said) or (found.chat_id, found.message_id) in self._seen or self._is_theirs(found.at):
            return True
        try:
            await self._pass_on(envelope)
        except Exception as error:
            logger.warning("What was missed in Slack couldn't be saved (%s)", type(error).__name__)
            return False
        if found.thread_id is None:
            self._to_read(Address(found.chat_id, found.message_id))
        return True

    # Who else listens

    def _is_theirs(self, at: datetime) -> bool:
        """Written while another server held the same keys. It didn't come down our line, so it went down theirs."""
        if self._shared_since is not None and at >= self._shared_since:
            return True
        return self._shared_before is not None and self._shared_before[0] <= at <= self._shared_before[1]

    async def _is_alone(self, hello: Hello) -> bool:
        overlap = 0 if hello.after_a_gap else 1  # the one before is still open
        return hello.lines <= 1 + overlap or hello.lines <= await self._runs.queue.workers() + overlap

    async def _whose_lines(self, hello: Hello) -> None:
        """More lines than ours: another server, or a stranger, holds the same keys and takes messages away. A
        restart overlaps for a moment, so it has to be true twice."""
        if hello is not self._latest:  # a newer line knows better
            return
        if await self._is_alone(hello):
            self._suspects = None
        elif self._suspects is None:
            self._suspects = utcnow()
            await asyncio.sleep(LOOK_AGAIN)
            self._line.renew()
        elif self._shared_since is None:
            await self._set_shared(self._suspects)

    async def _no_longer_shared(self, hello: Hello) -> None:
        """What was written until now went to the other server. After a gap of ours nobody knows when that one went, so
        only until we last heard something: an answer too many is better than a message nobody read."""
        if self._shared_since is not None:
            self._shared_before = self._shared_since, self._heard if hello.after_a_gap else utcnow()
        await self._set_shared(None)

    async def _set_shared(self, since: datetime | None) -> None:
        self._shared_since = since
        async with self._runs.sessionmaker() as db:
            await db.execute(update(ChannelApp).where(ChannelApp.id == self._app_id).values(shared_since=since))
            await db.commit()
