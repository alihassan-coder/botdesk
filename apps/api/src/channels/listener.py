"""Keeps a line open to Slack for every organization's app, where runs are executed (ADR 0063). An organization without
Slack costs nothing but one look at the apps every ten minutes.

What comes down a line goes through the door (`inbox`), and is confirmed once it returned. After a gap, and every ten
minutes for conversations used in the last day, the listener asks Slack for what it may have missed. What it has seen
already it knows by itself, so while nobody writes the database isn't touched.

**Nothing missed is dropped.** What has to be read stands in a list, new messages before old threads, and goes off it
when it was read and saved. Slack allows about fifty looks a minute: when it says so, the listener waits as long as it's
told and goes on at the same place. What still couldn't be read stays on the list for the next round, and until the
list is empty "heard up to" stays where it was, so that a restart begins there again."""

import asyncio
import contextlib
import logging
import uuid
from collections import OrderedDict
from collections.abc import Coroutine
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.channels.base import Address, Channel, ChannelError, Door, Envelope, Gone, Pressed, Refused, Said, Wait
from src.channels.slack.socket import Delivery, Hello, SlackLine
from src.core.database import as_utc, utcnow
from src.core.secrets import SecretUnreadable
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

_sleep = asyncio.sleep  # tests let time pass by themselves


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
                del self._kept[app_id]
                await line.stop()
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
        self._shared = app.shared_since is not None
        self._heard = as_utc(app.last_heard_at) if app.last_heard_at else utcnow()
        self._saved_at: datetime | None = None  # when how far we heard was last saved
        self._asked_at: datetime | None = None  # when the app was last looked at
        self._latest: Hello | None = None
        self._seen: OrderedDict[tuple[str, str], None] = OrderedDict()
        self._recent: dict[Address, datetime] = {}  # conversations and threads → last used
        self._after_a_gap = True  # every connected member's conversation has to be read, not only recent ones
        self._unread: set[Address] = set()  # still to be read, or something in it wasn't saved
        self._suspects = False
        self._tasks: set[asyncio.Task[None]] = set()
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
        for task in (self._task, *self._tasks):
            if task:
                task.cancel()
        await asyncio.gather(*(task for task in (self._task, *self._tasks) if task), return_exceptions=True)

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
        for task in self._tasks:
            task.cancel()

    def _later(self, work: Coroutine[Any, Any, None]) -> None:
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
            logger.warning("Slack's listener had trouble (%s)", type(error).__name__)

    # What comes in

    async def _take(self, delivery: Delivery) -> None:
        await self._pass_on(Envelope(self._app_id, delivery.kind, delivery.payload))

    async def _pass_on(self, envelope: Envelope) -> None:
        found = self._runs.channels.reads.read(
            envelope, team_id=str(self._about["team_id"]), own_user_id=str(self._about["bot_user_id"])
        )
        try:
            await self._door.receive(envelope)
        except Exception:
            if isinstance(found, Said):
                self._unread.add(Address(found.chat_id, found.thread_id))
            raise
        now = utcnow()
        if isinstance(found, Said):
            self._remember(found.chat_id, found.message_id)
            self._recent[Address(found.chat_id)] = now
            self._recent[Address(found.chat_id, found.thread_id or found.message_id)] = now
        if isinstance(found, (Said, Pressed)) and not self._behind:
            self._heard = now
        await self._note(SAVED_EVERY)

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
            if self._after_a_gap:
                await self._load_conversations()
                self._after_a_gap = False
                self._unread |= self._recent.keys()
            for place, used in list(self._recent.items()):
                if began - used <= RECENT:
                    self._unread.add(place)
                elif place not in self._unread:
                    del self._recent[place]
            left: set[Address] = set()
            # Reading puts more on the list: a message that was missed may have replies that were missed too.
            while places := self._unread - left:
                place = min(places, key=self._first)
                self._unread.discard(place)
                if not await self._read(place, since):
                    left.add(place)
                    self._unread.add(place)
            if not self._unread and not self._after_a_gap:
                self._heard = began
        if not self._behind:  # after a restart in a quiet month nobody hears that we were away
            await self._note(SAVED_WHEN_QUIET)

    def _first(self, place: Address) -> tuple[bool, float]:
        """New messages before threads, and what was used last before what's old: somebody may be waiting there."""
        used = self._recent.get(place)
        return place.thread_id is not None, -(used.timestamp() if used else 0.0)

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
        found = self._runs.channels.reads.read(
            envelope, team_id=str(self._about["team_id"]), own_user_id=str(self._about["bot_user_id"])
        )
        if not isinstance(found, Said) or (found.chat_id, found.message_id) in self._seen:
            return True
        try:
            await self._pass_on(envelope)
        except Exception as error:
            logger.warning("What was missed in Slack couldn't be saved (%s)", type(error).__name__)
            return False
        if found.thread_id is None:
            self._unread.add(Address(found.chat_id, found.message_id))
        return True

    # Who else listens

    async def _whose_lines(self, hello: Hello) -> None:
        """More lines than ours: another server, or a stranger, holds the same keys and takes messages away. A
        restart overlaps for a moment, so it has to be true twice."""
        if hello is not self._latest:  # a newer line knows better
            return
        overlap = 0 if hello.after_a_gap else 1  # the one before is still open
        if hello.lines <= 1 + overlap or hello.lines <= await self._runs.queue.workers() + overlap:
            self._suspects = False
            if self._shared:
                await self._set_shared(None)
            return
        if not self._suspects:
            self._suspects = True
            await asyncio.sleep(LOOK_AGAIN)
            self._line.renew()
            return
        if not self._shared:
            await self._set_shared(utcnow())

    async def _set_shared(self, since: datetime | None) -> None:
        self._shared = since is not None
        async with self._runs.sessionmaker() as db:
            await db.execute(update(ChannelApp).where(ChannelApp.id == self._app_id).values(shared_since=since))
            await db.commit()
