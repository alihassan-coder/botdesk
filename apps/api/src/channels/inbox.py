"""The door: everything from a messaging app comes through `Inbox.receive` (ADR 0063).

First **who is this?**, by ids nobody can choose. Only for a connected member of the organization is anything saved,
fetched or answered. Then a message goes the way every message goes: through the web's own `post_message`, as that
member. What arrived is remembered by its id, so a repeat does nothing.

Sentences back to the person (help, "that file is too big") go out in the background and may be lost with the process.
What bots say goes through the outbox and isn't."""

import logging
import re
import uuid
from collections.abc import Coroutine
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import Access
from src.channels import cards
from src.channels.base import (
    Address,
    Button,
    Card,
    ChannelError,
    Envelope,
    Left,
    NoSuchChat,
    Pressed,
    Refused,
    Said,
    Sender,
    Text,
)
from src.channels.deferred import read_files_job
from src.controllers import run_controller, thread_controller
from src.core.database import as_utc, utcnow
from src.core.errors import AppError
from src.core.rate_limit import Limit, RateLimiter
from src.models import Bot, ChannelAccount, ChannelApp, ChannelChat, ChannelUpdate, Organization, Run, Thread, User
from src.models.run import FINISHED_STATUSES
from src.runtime.runner import RunManager
from src.schemas.thread import MAX_ATTACHMENTS, MessageIn
from src.services import (
    channel_service,
    file_history,
    file_service,
    organization_service,
    storage_service,
    thread_service,
)
from src.services.credential_vault import CredentialVault

logger = logging.getLogger(__name__)

TOO_LATE = timedelta(hours=12)  # older than this isn't answered, only mentioned
A_MINUTE = Limit(20, 60)
ONCE_A_DAY = Limit(1, 24 * 3600)
LONGEST = 20_000  # characters of a message, as in the web (`MessageIn`)
TITLE = 60
FETCH_AGAIN = (timedelta(seconds=30), timedelta(minutes=2), timedelta(minutes=10))

HELP = (
    "Write to me here like you do in BotDesk. A new message starts a new chat; reply in its thread to go on.\n\n"
    "Start with a bot's name to reach another one: “Max, …”. In a thread, @Max brings Max in.\n\n"
    "Send one of these words alone:\n\n"
    "- `bots`: everyone who can help you\n"
    "- `stop`: stop what's being worked on\n"
    "- `approvals`: what waits for your yes\n"
    "- `disconnect`: end the connection between Slack and BotDesk"
)
STRANGER = "This is for people who use BotDesk at {org}."
ASK = "Connect this Slack account to {name} ({email}) in BotDesk?"
ASK_ABOUT = (
    "Then you can write to {name}'s bots from here, and they answer you here. Say yes only if that's you and you just "
    "asked for this code in BotDesk."
)
YES, NO = "Yes, that's me", "No"
BAD_CODE = "This code doesn't work any more. Get a new one in BotDesk under Settings → Slack."
NOT_CONNECTED = "Not connected. Nothing changed."
CONNECTED = "Connected to {name} in BotDesk."
ALREADY = "You're connected already, as {name}. To connect someone else, send disconnect first."
HELLO = (
    "Hi {name}, I'm {bot}. Write to me here like you do in BotDesk. Start a message with a bot's name to reach someone "
    "else. Send `help` for the rest."
)
GREETING = "Hi, I'm {bot}. Write to me in this thread."
DISCONNECTED = "Disconnected. Your bots don't hear you here any more. Your chats are still in BotDesk."
SHARED = "I can't read shared messages yet. Paste the part you mean."
SLOW = "That's a lot at once, and I left some of it out. Wait a minute, then send it again."
MISSED = "I was away and didn't answer what you wrote before. If you still need it, please send it again."
NO_BOTS = "There are no bots in your organization yet. Hire one in BotDesk first."
TOO_LONG = f"That's too long for one message. Send at most {LONGEST:,} characters, or put it in a file."
STOPPED, NOTHING_TO_STOP = "Stopped.", "Nothing was being worked on."
NOTHING_WAITS = "Nothing waits for your yes."
FILE_TOO_BIG = "“{name}” is too big. I can take files up to {size}."
FILE_LOST = "I couldn't get “{name}” from Slack. Please send it again."
TOO_MANY_FILES = f"I can take {MAX_ATTACHMENTS} files at a time. Send the rest in another message."

_CONNECT = re.compile(r"^\W*connect\W+([a-z0-9][a-z0-9 -]{10,40}?)\W*$", re.IGNORECASE)
_WORD = re.compile(r"^\W*(help|bots|stop|approvals|disconnect)\W*$", re.IGNORECASE)


class WrongApp(Exception):
    """Not for this app, so it isn't confirmed either: should we be wrong about that, it comes again."""


@dataclass(frozen=True)
class Known:
    """A connected member of the organization, checked just now."""

    account: ChannelAccount
    access: Access


class Inbox:
    """`channels.base.Door`."""

    def __init__(self, runs: RunManager, limits: RateLimiter | None = None) -> None:
        self._runs = runs
        self._hub = runs.channels
        self._limits = limits or RateLimiter()
        self._vault = CredentialVault.from_settings(runs.settings)
        self._web = runs.settings.web_app_url.rstrip("/")

    async def receive(self, envelope: Envelope) -> None:
        try:
            await self._receive(envelope)
        except IntegrityError:  # two messages started the same thing at the same moment: now it's there
            await self._receive(envelope)

    async def _receive(self, envelope: Envelope) -> None:
        async with self._runs.sessionmaker() as db:
            app = await db.get(ChannelApp, envelope.app_id)
            if app is None or app.org_id is None:  # removed meanwhile
                return
            if self._hub.reads.for_another_app(envelope, own_app_id=str(app.about.get("app_id") or "")):
                await channel_service.may_be_two_apps(db, app.id)
                await db.commit()
                raise WrongApp("A delivery names another Slack app.")
            own = str(app.about["bot_user_id"])
            match self._hub.reads.read(envelope, team_id=str(app.about["team_id"]), own_user_id=own):
                case Said() as said:
                    await self._said(db, app, app.org_id, said)
                case Pressed() as pressed:
                    await self._pressed(db, app, app.org_id, pressed)
                case Left():
                    await self._stop_for_good(db, app, channel_service.REMOVED_THERE)
                case None:
                    pass

    async def _stop_for_good(self, db: AsyncSession, app: ChannelApp, why: str) -> None:
        if app.state == "broken" and app.last_error == why:
            return
        await channel_service.broken(db, app.id, why)
        await self._runs.queue.defer(channel_service.refresh_job(), db=db)
        await db.commit()

    # Who is this?

    async def _who(self, db: AsyncSession, app: ChannelApp, org_id: uuid.UUID, sender: Sender) -> Known | None:
        """The one question everything passes: messages, presses and files."""
        if sender.foreign or sender.team_id != app.about["team_id"]:
            return None
        account = await channel_service.account_there(db, app.id, sender.user_id)
        if account is None:
            return None
        found = await organization_service.org_and_role(db, org_id=org_id, user_id=account.user_id)
        user = await db.get(User, account.user_id)
        if found is None or user is None:
            return None
        org, role = found
        return Known(account, Access(org=org, user=user, role=role))

    async def _stranger(self, db: AsyncSession, app: ChannelApp, said: Said) -> None:
        """Nothing they wrote is kept. A code is the one thing we listen for, and then one sentence a day."""
        if said.sender.foreign:  # another company's: not even with a code
            return
        if (sent := _CONNECT.match(said.text)) and not said.files:
            if self._limits.hit((f"code:{app.id}:{said.sender.user_id}", Limit(5, 600))) is not None:
                return
            claim = await channel_service.claim(db, app, sent.group(1), said.sender)
            await db.commit()
            if claim is None:
                self._say(app, Address(said.chat_id), BAD_CODE)
                return
            name = claim.user.name
            question = Card(
                ASK.format(name=name, email=_masked(claim.user.email)),
                [ASK_ABOUT.format(name=name)],
                [Button(YES, "yes", str(claim.code_id), look="primary"), Button(NO, "no", str(claim.code_id))],
            )
            self._say(app, Address(said.chat_id), question)
            return
        if self._limits.hit((f"stranger:{app.id}:{said.sender.user_id}", ONCE_A_DAY)) is None:
            org = await db.get(Organization, app.org_id)
            card = Card(
                STRANGER.format(org=org.name if org else app.name),
                buttons=[Button("Open BotDesk", url=f"{self._web}/settings/slack")],
            )
            self._say(app, Address(said.chat_id), card)

    # Messages

    async def _said(self, db: AsyncSession, app: ChannelApp, org_id: uuid.UUID, said: Said) -> None:
        known = await self._who(db, app, org_id, said.sender)
        if known is None:
            await self._stranger(db, app, said)
            return
        account = known.account
        if said.at < as_utc(account.linked_at):  # written before they were anyone here
            return
        if app.last_error == channel_service.DIFFERENT_APPS:  # it answered them when they connected, so it isn't so
            app.last_error = None
        here = Address(said.chat_id, said.thread_id or said.message_id)
        now = utcnow()
        update_row = ChannelUpdate(
            channel_app_id=app.id,
            external_chat_id=said.chat_id,
            external_message_id=said.message_id,
            external_thread_id=said.thread_id,
            account_id=account.id,
            state="done",
        )
        db.add(update_row)
        try:
            await db.flush()
        except IntegrityError:  # a repeat
            await db.rollback()
            return
        account.external_dm_id = said.chat_id

        if now - said.at > TOO_LATE:
            update_row.state = "late"
            await db.commit()
            if self._limits.hit((f"missed:{account.id}", Limit(1, 3600))) is None:
                self._say(app, Address(said.chat_id), MISSED)
            return
        live = now - said.at < timedelta(minutes=1)  # what is read back after a gap comes all at once
        if live and self._limits.hit((f"member:{account.id}", A_MINUTE)) is not None:
            update_row.state = "refused"
            await db.commit()
            if self._limits.hit((f"slow:{account.id}", Limit(1, 60))) is None:
                self._say(app, here, SLOW)
            return
        if not said.files and (word := _WORD.match(said.text)):
            await self._word(db, app, known, word.group(1).lower(), said)
            return
        if not said.files and _CONNECT.match(said.text):
            await db.commit()
            self._say(app, here, ALREADY.format(name=known.access.user.name))
            return
        if said.left_out:
            self._say(app, here, SHARED)
        if said.files:
            update_row.state = "reading"
            await self._runs.queue.defer(read_files_job(update_row.id), db=db)
            await db.commit()
            return
        if not said.text:
            await db.commit()
            return
        await self._into_a_chat(db, app, known, said, [])

    async def _into_a_chat(
        self, db: AsyncSession, app: ChannelApp, known: Known, said: Said, attachments: list[uuid.UUID]
    ) -> None:
        """The message, its chat when the thread is new, and the runs, all saved together."""
        here = Address(said.chat_id, said.thread_id or said.message_id)
        app_id, access = app.id, known.access
        if len(said.text) > LONGEST:
            await self._refuse(db, app, said, here, TOO_LONG)
            return
        try:
            chat = await self._chat_for(db, app, known, said)
            if chat is None:
                await db.commit()
                self._say(app, here, NO_BOTS)
                return
            if isinstance(chat, Bot):  # only a name: "Max"
                await db.commit()
                self._greet(app, known, chat)
                return
            chat.last_used_at = utcnow()
            org_bots = await channel_service.bots(db, access.org.id)
            body = MessageIn(text=_with_handles(said.text, org_bots), attachments=attachments)
            await thread_controller.post_message(db, access, self._runs, chat.thread_id, body)
        except AppError as error:
            await db.rollback()
            fresh = await db.get(ChannelApp, app_id)
            if fresh:
                await self._refuse(db, fresh, said, here, error.message)

    async def _refuse(self, db: AsyncSession, app: ChannelApp, said: Said, here: Address, why: str) -> None:
        """The person hears why, and a repeat of the same message changes nothing."""
        done = await db.execute(
            update(ChannelUpdate)
            .where(
                ChannelUpdate.channel_app_id == app.id,
                ChannelUpdate.external_chat_id == said.chat_id,
                ChannelUpdate.external_message_id == said.message_id,
            )
            .values(state="refused")
            .returning(ChannelUpdate.id)
        )
        if done.first() is None and (
            account := await channel_service.account_there(db, app.id, said.sender.user_id)
        ):  # it went with the transaction that failed
            db.add(
                ChannelUpdate(
                    channel_app_id=app.id,
                    external_chat_id=said.chat_id,
                    external_message_id=said.message_id,
                    external_thread_id=said.thread_id,
                    account_id=account.id,
                    state="refused",
                )
            )
        await db.commit()
        self._say(app, here, why)

    async def _chat_for(self, db: AsyncSession, app: ChannelApp, known: Known, said: Said) -> ChannelChat | Bot | None:
        """The chat this belongs in; a new message or an unknown thread starts one. A bot, when its name was all they
        wrote. Nothing when there are no bots."""
        if said.thread_id and (
            chat := await db.scalar(
                select(ChannelChat).where(
                    ChannelChat.channel_app_id == app.id,
                    ChannelChat.external_chat_id == said.chat_id,
                    ChannelChat.external_thread_id == said.thread_id,
                    ChannelChat.account_id == known.account.id,
                )
            )
        ):
            return chat
        org_id = known.access.org.id
        named, rest = _named(said.text, await channel_service.bots(db, org_id))
        bot = named or await channel_service.answers_first(db, org_id, known.account)
        if bot is None:
            return None
        if named and not rest and not said.files and not said.thread_id:
            return named
        return await self._begin(db, app, known, bot, said.thread_id or said.message_id, _title(rest or said.text, bot))

    async def _begin(
        self, db: AsyncSession, app: ChannelApp, known: Known, bot: Bot, their_thread: str | None, title: str
    ) -> ChannelChat:
        thread = await thread_service.begin_dm(
            db, user_id=known.access.user.id, bot=bot, title=title, began_in=channel_service.SLACK
        )
        chat = ChannelChat(
            channel_app_id=app.id,
            account_id=known.account.id,
            thread_id=thread.id,
            external_chat_id=known.account.external_dm_id,
            external_thread_id=their_thread,
        )
        db.add(chat)
        await db.flush()
        return chat

    # Files

    async def read_files(self, update_id: uuid.UUID, attempt: int) -> None:
        """The job behind a message with files. It asks for the message again, since nothing in it was kept, then
        fetches what fits and puts all of it into the chat."""
        async with self._runs.sessionmaker() as db:
            row = await db.get(ChannelUpdate, update_id)
            app = await db.get(ChannelApp, row.channel_app_id) if row and row.state == "reading" else None
            if row is None or app is None or app.org_id is None:
                return
            place = Address(row.external_chat_id, row.external_thread_id)
            here = Address(row.external_chat_id, row.external_thread_id or row.external_message_id)
            message_id, org_id = row.external_message_id, app.org_id
            channel, about = self._hub.speak(app), app.about
            most = await storage_service.largest_file(db, org_id, self._runs.settings)
            await db.commit()  # nothing open while Slack is asked
            try:
                envelope = await channel.read_again(place, message_id)
                said = envelope and self._hub.reads.read(
                    envelope, team_id=str(about["team_id"]), own_user_id=str(about["bot_user_id"])
                )
                if not isinstance(said, Said):  # taken away there meanwhile
                    await self._settle(db, update_id, "refused")
                    return
                known = await self._who(db, app, org_id, said.sender)
                await db.commit()
                if known is None:
                    await self._settle(db, update_id, "refused")
                    return
                fetched: list[tuple[str, str | None, bytes]] = []
                for file in said.files[:MAX_ATTACHMENTS]:
                    if file.trouble:
                        self._say(app, here, file.trouble)
                    elif file.size > most:
                        self._say(app, here, FILE_TOO_BIG.format(name=file.name, size=_size(most)))
                    else:
                        try:
                            data = await channel.fetch(file, most)
                            fetched.append((file.name, file.content_type, data))
                        except Refused as refused:
                            too_big = refused.code == "too_big"
                            why = FILE_TOO_BIG if too_big else FILE_LOST
                            self._say(app, here, why.format(name=file.name, size=_size(most)))
            except ChannelError as error:
                await self._fetch_later(db, app, here, update_id, attempt, error)
                return
            if len(said.files) > MAX_ATTACHMENTS:
                self._say(app, here, TOO_MANY_FILES)
            await self._with_files(db, app, known, said, update_id, fetched)

    async def _with_files(
        self,
        db: AsyncSession,
        app: ChannelApp,
        known: Known,
        said: Said,
        update_id: uuid.UUID,
        fetched: list[tuple[str, str | None, bytes]],
    ) -> None:
        settings, here = self._runs.settings, Address(said.chat_id, said.thread_id or said.message_id)
        claimed = await db.scalar(  # of two jobs for one message, one goes on
            update(ChannelUpdate)
            .where(ChannelUpdate.id == update_id, ChannelUpdate.state == "reading")
            .values(state="done")
            .returning(ChannelUpdate.id)
        )
        if claimed is None:
            await db.rollback()
            return
        if not fetched and not said.text:
            await db.commit()
            return
        chat = await self._chat_for(db, app, known, said)
        if not isinstance(chat, ChannelChat):
            await db.commit()
            self._say(app, here, NO_BOTS)
            return
        thread = await db.get(Thread, chat.thread_id)
        bot = await db.get(Bot, thread.bot_id) if thread and thread.bot_id else None
        org_id, app_id = known.access.org.id, app.id
        saved: list[uuid.UUID] = []
        try:
            if fetched:
                row = await storage_service.find(db, org_id)
                storage = await storage_service.open_storage(row, org_id, settings, self._vault, db=db)
                for name, kind, data in fetched:
                    file = await file_service.save(
                        db,
                        storage,
                        org_id=org_id,
                        bot=bot,
                        path=name.replace("/", "-").replace("\\", "-"),
                        data=data,
                        content_type=kind,
                        settings=settings,
                        user_id=known.access.user.id,
                        keep_both=True,
                    )
                    saved.append(file.id)
            chat.last_used_at = utcnow()
            text = _with_handles(said.text, await channel_service.bots(db, org_id))[:LONGEST]
            body = MessageIn(text=text, attachments=saved)
            await thread_controller.post_message(db, known.access, self._runs, chat.thread_id, body)
            await file_history.commit(db)
        except AppError as error:
            await db.rollback()
            if fresh := await db.get(ChannelApp, app_id):
                await self._refuse(db, fresh, said, here, error.message)

    async def _fetch_later(
        self, db: AsyncSession, app: ChannelApp, here: Address, update_id: uuid.UUID, attempt: int, why: ChannelError
    ) -> None:
        logger.info("A file from Slack isn't here yet (%s)", type(why).__name__)
        if attempt >= len(FETCH_AGAIN):
            await self._settle(db, update_id, "refused")
            self._say(app, here, FILE_LOST.format(name="your file"))
            return
        await self._runs.queue.defer(read_files_job(update_id, attempt + 1, utcnow() + FETCH_AGAIN[attempt]))

    async def _settle(self, db: AsyncSession, update_id: uuid.UUID, state: str) -> None:
        await db.execute(update(ChannelUpdate).where(ChannelUpdate.id == update_id).values(state=state))
        await db.commit()

    # Words

    async def _word(self, db: AsyncSession, app: ChannelApp, known: Known, word: str, said: Said) -> None:
        here = Address(said.chat_id, said.thread_id)
        org_id, account = known.access.org.id, known.account
        if word == "disconnect":
            await channel_service.unlink(db, app, account)
            await db.commit()
            self._say(app, here, DISCONNECTED)
            return
        if word == "stop":
            going = await self._going(db, account, said.thread_id)
            await db.commit()
            for run_id in going:
                await self._runs.stop(run_id)
            self._say(app, here, STOPPED if going else NOTHING_TO_STOP)
            return
        answer: Card | str = HELP
        if word == "bots":
            there = await channel_service.bots(db, org_id)
            buttons = [Button(bot.name, "bot", str(bot.id)) for bot in there[:100]]
            answer = Card("Who do you want to write to?", buttons=buttons) if there else NO_BOTS
        elif word == "approvals":
            waiting = await cards.waiting(db, known.access, self._runs, account.id)
            answer = NOTHING_WAITS
            if waiting:
                title = "1 thing waits" if len(waiting) == 1 else f"{len(waiting)} things wait"
                button = Button("Open in BotDesk", url=f"{self._web}/approvals")
                answer = Card(f"{title} for your yes", waiting, [button])
        await db.commit()
        self._say(app, here, answer)

    async def _going(self, db: AsyncSession, account: ChannelAccount, their_thread: str | None) -> list[uuid.UUID]:
        query = (
            select(Run.id)
            .join(ChannelChat, ChannelChat.thread_id == Run.thread_id)
            .where(ChannelChat.account_id == account.id, Run.status.not_in(FINISHED_STATUSES))
        )
        if their_thread:
            query = query.where(ChannelChat.external_thread_id == their_thread)
        return list(await db.scalars(query))

    # Presses

    async def _pressed(self, db: AsyncSession, app: ChannelApp, org_id: uuid.UUID, pressed: Pressed) -> None:
        """What a button carries proves nothing: each action looks up whose it is."""
        if pressed.action in ("yes", "no"):
            await self._answers_code(db, app, org_id, pressed)
            return
        known = await self._who(db, app, org_id, pressed.sender)
        if known is None or pressed.chat_id != known.account.external_dm_id:
            return
        subject = _uuid(pressed.value.partition(":")[0])
        if subject is None:
            return
        match pressed.action:
            case "bot":
                bot = await db.get(Bot, subject)
                if bot and bot.org_id == org_id:
                    await db.commit()
                    self._greet(app, known, bot)
            case "stop":
                mine = await db.scalar(
                    select(Run.id)
                    .join(ChannelChat, ChannelChat.thread_id == Run.thread_id)
                    .where(Run.id == subject, ChannelChat.account_id == known.account.id)
                )
                if mine:
                    await run_controller.cancel_run(db, known.access, self._runs, mine)
            case "approve" | "deny":
                await cards.press(db, self._runs, app, known.account, known.access, pressed)

    async def _answers_code(self, db: AsyncSession, app: ChannelApp, org_id: uuid.UUID, pressed: Pressed) -> None:
        """Only whoever sent the code, from our own workspace. For everyone else nothing happens."""
        code_id, app_id = _uuid(pressed.value), app.id
        if code_id is None or pressed.sender.foreign:
            return
        if await channel_service.someone_elses_code(db, app, code_id, pressed.sender):
            return
        where = Address(pressed.chat_id, pressed.thread_id)
        if pressed.action == "no":
            await channel_service.refuse_code(db, app, code_id, pressed.sender)
            await db.commit()
            self._change(app, where, pressed.message_id, Card(NOT_CONNECTED))
            return
        try:
            account, user = await channel_service.link(db, app, code_id, pressed)
        except AppError:
            await db.rollback()
            fresh = await db.get(ChannelApp, app_id)
            if fresh and await channel_service.account_there(db, fresh.id, pressed.sender.user_id) is None:
                self._change(fresh, where, pressed.message_id, Card(BAD_CODE))
            return
        bot = await channel_service.answers_first(db, org_id, account)
        await db.commit()
        self._change(app, where, pressed.message_id, Card(CONNECTED.format(name=user.name)))
        first = user.name.split()[0] if user.name.split() else user.name
        self._say(app, where, HELLO.format(name=first, bot=bot.name) if bot else NO_BOTS, by=bot.name if bot else None)

    def _greet(self, app: ChannelApp, known: Known, bot: Bot) -> None:
        """A thread that starts with this bot. Its first message is the bot's, so it has to be there before the chat
        can be tied to it."""
        channel, name = self._hub.speak(app), bot.name
        app_id, bot_id, account_id, dm = app.id, bot.id, known.account.id, known.account.external_dm_id

        async def greet() -> None:
            text = Text(GREETING.format(bot=name), by=name)
            their_id = await channel.send(Address(dm), text, channel_service.new_mark())
            async with self._runs.sessionmaker() as fresh:
                here = await fresh.get(ChannelApp, app_id)
                there = await fresh.get(Bot, bot_id)
                account = await fresh.get(ChannelAccount, account_id)
                if here and there and account:
                    known_now = Known(account, known.access)
                    await self._begin(fresh, here, known_now, there, their_id, name)
                    await fresh.commit()

        self._runs.in_background(self._quietly(app.id, greet()))

    # Saying something back

    def _say(self, app: ChannelApp, where: Address, what: str | Card, *, by: str | None = None) -> None:
        said = Text(what, by=by) if isinstance(what, str) else what
        channel = self._hub.speak(app)

        async def say() -> None:
            try:
                await channel.send(where, said, channel_service.new_mark())
            except Refused as refused:
                if isinstance(refused, NoSuchChat) or isinstance(said, Text) or not any(b.url for b in said.buttons):
                    raise
                await channel.send(where, said.in_words, channel_service.new_mark())

        self._runs.in_background(self._quietly(app.id, say()))

    def _change(self, app: ChannelApp, where: Address, message_id: str, card: Card) -> None:
        self._runs.in_background(self._quietly(app.id, self._hub.speak(app).edit(where, message_id, card)))

    async def _quietly(self, app_id: uuid.UUID, work: Coroutine[Any, Any, None]) -> None:
        try:
            await work
        except NoSuchChat:
            # Somebody wrote there a moment ago, and the key that answers doesn't know the conversation. Settings says
            # what that looks like; nothing is switched off for it.
            async with self._runs.sessionmaker() as db:
                await channel_service.may_be_two_apps(db, app_id)
                await db.commit()
        except ChannelError as error:
            logger.info("A sentence didn't reach Slack (%s)", type(error).__name__)


def _named(text: str, bots: list[Bot]) -> tuple[Bot | None, str]:
    """`Max, an invoice please`, `Max: …` and `@Max …` are for Max. A name alone counts too. Of two that fit, the
    longer one."""
    names = [(name, bot) for bot in bots for name in {bot.name, bot.handle}]
    for name, bot in sorted(names, key=lambda pair: -len(pair[0])):
        spoken = r"\s+".join(re.escape(part) for part in name.split())
        found = re.match(rf"\s*(?:@{spoken}(?![\w-])[\s,:]*|{spoken}\s*(?:[,:]\s*|$))", text, re.IGNORECASE)
        if spoken and found:
            return bot, text[found.end() :].strip()
    return None, text


def _with_handles(text: str, bots: list[Bot]) -> str:
    """BotDesk knows a mention by its handle: `@Release Notes` → `@release-notes`."""
    for bot in sorted(bots, key=lambda each: -len(each.name)):
        if bot.name.lower() == bot.handle or not bot.name.strip():
            continue
        spoken = r"\s+".join(re.escape(part) for part in bot.name.split())
        text = re.sub(rf"(?<![\w@.])@{spoken}(?![\w-])", f"@{bot.handle}", text, flags=re.IGNORECASE)
    return text


def _title(text: str, bot: Bot) -> str:
    line = " ".join(text.split())
    if not line:
        return bot.name
    return line if len(line) <= TITLE else f"{line[: TITLE - 1].rstrip()}…"


def _masked(email: str) -> str:
    """`s…@acme.com`: enough to recognise your own, not enough to learn someone else's."""
    name, _, host = email.partition("@")
    return f"{name[:1]}…@{host}"


def _size(size: int) -> str:
    return f"{size // (1024 * 1024)} MB"


def _uuid(value: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(value)
    except ValueError:
        return None
