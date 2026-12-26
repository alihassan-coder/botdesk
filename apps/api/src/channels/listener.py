"""Keeps a line open to Slack for every organization's app, where runs are executed (ADR 0063).

What comes down a line goes through the door (`inbox`), and is confirmed once it returned. After a gap, and every ten
minutes for conversations used in the last day, the listener asks Slack for what it may have missed. What it has seen
already it knows by itself, so while nobody writes the database isn't touched."""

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

from src.channels.base import Channel, ChannelError, Door, Envelope, Gone, Pressed, Refused, Said, Wait
from src.channels.slack.socket import Delivery, Hello, SlackLine
from src.core.database import as_utc, utcnow
from src.core.secrets import SecretUnreadable
from src.models import ChannelAccount, ChannelApp, ChannelChat
from src.runtime.runner import RunManager
from src.services import channel_service

logger = logging.getLogger(__name__)

READ_BACK_EVERY = 600.0  # seconds
OVERLAP = timedelta(minutes=15)  # read back from this long before the last time everything was fine
THREADS_FROM = timedelta(days=7)  # after a gap, replies in threads used since then are looked for
RECENT = timedelta(days=1)
LOOK_AGAIN = 180.0  # seconds, before saying that somebody else holds the same keys: a restart overlaps too
SAVED_EVERY = timedelta(minutes=1)  # `last_heard_at`
REMEMBERED = 5_000
START_AGAIN = 60.0


class Listener:
    def __init__(self, runs: RunManager, door: Door) -> None:
        self._runs = runs
        self._door = door
        self._kept: dict[uuid.UUID, AppLine] = {}

    async def run(self) -> None:
        """Until it's cancelled. Looks at the organizations' apps now, and again when one changed."""
        changed = self._runs.channels.changed
        try:
            while True:
                changed.clear()
                try:
                    await self._look()
                except Exception as error:
                    logger.warning("Slack's apps couldn't be read (%s)", type(error).__name__)
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(changed.wait(), START_AGAIN)
                    continue
                await changed.wait()
        finally:
            await asyncio.gather(*(line.stop() for line in self._kept.values()))

    async def _look(self) -> None:
        async with self._runs.sessionmaker() as db:
            apps = {
                app.id: app
                for app in await db.scalars(select(ChannelApp).where(ChannelApp.kind == channel_service.SLACK))
            }
        for app_id, line in list(self._kept.items()):  # old ones close first: an old key must stop working at once
            app = apps.get(app_id)
            if app is None or app.keys_version != line.version or (line.ended and app.state == "on"):
                del self._kept[app_id]
                await line.stop()
            elif app.state != "on" and not line.tries:  # it broke meanwhile: quiet until somebody does something
                await line.stop()
        for app_id, app in apps.items():
            if app.last_error == channel_service.DIFFERENT_APPS:
                continue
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
        self._saved_at: datetime | None = None
        self._all_well = True  # nothing failed to be saved since the last complete reading back
        self._seen: OrderedDict[tuple[str, str], None] = OrderedDict()
        self._recent: dict[tuple[str, str | None], datetime] = {}  # (conversation, thread) → last used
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
            self._all_well = False
            raise
        now = utcnow()
        if isinstance(found, Said):
            self._remember(found.chat_id, found.message_id)
            self._recent[(found.chat_id, None)] = now
            self._recent[(found.chat_id, found.thread_id or found.message_id)] = now
        if isinstance(found, (Said, Pressed)) and self._all_well:
            self._heard = now
        if self._saved_at is None or now - self._saved_at > SAVED_EVERY:
            self._saved_at = now
            await self._note(now)

    async def _note(self, now: datetime) -> None:
        """At most once a minute, while something comes in: how far we heard, and whether the app is still ours."""
        try:
            async with self._runs.sessionmaker() as db:
                version = await db.scalar(
                    update(ChannelApp)
                    .where(ChannelApp.id == self._app_id)
                    .values(last_heard_at=self._heard if self._all_well else ChannelApp.last_heard_at)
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
        self._later(self._after_opening(hello))

    async def _after_opening(self, hello: Hello) -> None:
        if self.tries or (hello.app_id and hello.app_id != self._about.get("app_id")):
            await self._works(hello.app_id)
        await self._read_what_was_missed(everything=hello.after_a_gap)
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
            await self._logged(self._read_what_was_missed(everything=False))

    async def _read_what_was_missed(self, *, everything: bool) -> None:
        """`everything`: every connected member's conversation, after a gap. Else only what was used lately."""
        assert self._channel is not None
        async with self._read_back:
            began, since = utcnow(), self._heard - OVERLAP
            everything = everything or not self._all_well  # what couldn't be read or saved may be anywhere
            if everything:
                await self._load_conversations()
            for place, used in list(self._recent.items()):
                if not everything and began - used > RECENT:
                    del self._recent[place]
            conversations: dict[str, list[str]] = {}
            for chat_id, thread_id in self._recent:
                threads = conversations.setdefault(chat_id, [])
                if thread_id:
                    threads.append(thread_id)
            self._all_well = True
            for chat_id, threads in conversations.items():
                for envelope in await self._patiently(chat_id, threads, since):
                    await self._if_new(envelope)
            if self._all_well and conversations:
                self._heard = began

    async def _load_conversations(self) -> None:
        async with self._runs.sessionmaker() as db:
            for chat_id in await self._linked(db):
                self._recent.setdefault((chat_id, None), utcnow() - RECENT)
            rows = await db.execute(
                select(ChannelChat.external_chat_id, ChannelChat.external_thread_id, ChannelChat.last_used_at).where(
                    ChannelChat.channel_app_id == self._app_id,
                    ChannelChat.external_thread_id.is_not(None),
                    ChannelChat.last_used_at > utcnow() - THREADS_FROM,
                )
            )
            for chat_id, thread_id, used in rows:
                self._recent.setdefault((chat_id, thread_id), as_utc(used))
                self._recent[(chat_id, None)] = max(self._recent.get((chat_id, None), as_utc(used)), as_utc(used))

    async def _linked(self, db: AsyncSession) -> list[str]:
        mine = select(ChannelAccount.external_dm_id).where(ChannelAccount.channel_app_id == self._app_id)
        return list(await db.scalars(mine))

    async def _patiently(self, chat_id: str, threads: list[str], since: datetime) -> list[Envelope]:
        assert self._channel is not None
        for _ in range(5):
            try:
                return await self._channel.missed(chat_id, threads, since)
            except Wait as wait:
                await asyncio.sleep(wait.seconds)
            except ChannelError as error:
                logger.info("Slack couldn't be read back (%s)", type(error).__name__)
                break
        self._all_well = False
        return []

    async def _if_new(self, envelope: Envelope) -> None:
        """Our own messages and what we heard already end here, without the database."""
        found = self._runs.channels.reads.read(
            envelope, team_id=str(self._about["team_id"]), own_user_id=str(self._about["bot_user_id"])
        )
        if not isinstance(found, Said) or (found.chat_id, found.message_id) in self._seen:
            return
        with contextlib.suppress(Exception):  # it stays `not _all_well`, and is read again
            await self._pass_on(envelope)

    # Who else listens

    async def _whose_lines(self, hello: Hello) -> None:
        """More lines than ours: another server, or a stranger, holds the same keys and takes messages away. A
        restart overlaps for a moment, so it has to be true twice."""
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
