"""Brings a messaging app up to date with a chat (ADR 0063).

`run_events` is the list of everything that happens in a chat, committed in order, and each linked chat remembers how
far it got (`sent_up_to`). The job behind this looks at what came after, works out from the database what should be
there now, and sends what's missing. So nothing that writes events has to know about Slack.

**Exactly once.** A message is a row (`sending`) before it's a call. Known not to have arrived: it's sent again.
Nobody knows: its mark is looked for first. `sent` rows are never sent again.

**Never gone without a word.** An answer the app refuses comes once more without formatting, and refused again a card
says where it is.

**One at a time for each conversation:** the job holds its lock. After trouble a chat rests until `try_at`; a job soon
after, or the timed `catch_up`, goes on. What is due and when that's next are `due` and `next_due`, side by side."""

import asyncio
import contextlib
import hashlib
import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from sqlalchemy import ColumnElement, and_, delete, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import Access
from src.channels import cards
from src.channels.base import (
    Address,
    Button,
    Card,
    Channel,
    ChannelError,
    Document,
    Gone,
    MaybeSent,
    NotSent,
    Refused,
    Text,
    Upload,
    Wait,
)
from src.channels.deferred import later_job, send_job
from src.core.database import as_utc, utcnow
from src.core.errors import AppError, NotFound
from src.core.secrets import SecretUnreadable
from src.models import (
    Bot,
    ChannelAccount,
    ChannelApp,
    ChannelChat,
    ChannelDelivery,
    ChannelUpdate,
    File,
    LocalTurn,
    Message,
    Run,
    RunEvent,
    Thread,
    ToolExecution,
    User,
)
from src.models.channel import Subject
from src.models.desktop import OPEN_TURN_STATES
from src.runtime.runner import RunManager
from src.services import channel_service, file_service, organization_service, thread_service
from src.services.credential_vault import CredentialVault

logger = logging.getLogger(__name__)

# What can change how the chat looks over there.
SHOWN = (
    "message_saved",
    "approval_requested",
    "approval_decided",
    "approval_opinion",
    "run_started",
    "run_resumed",
    "run_failed",
    "run_finished",
    "run_needs_attention",
    "run_waiting_desktop",
)
WORKING = ("queued", "running", "waiting_handoff", "waiting_desktop")
WORKING_AFTER = 4.0  # seconds: a quick answer needs no "Ada is working"
WORKING_CHANGES = 5.0
LOOK_AFTER = 10.0  # seconds, before looking whether it arrived after all
LOOK_FOR = timedelta(hours=1)  # when even looking fails for so long, it's sent again
AGAIN = (30.0, 120.0, 600.0, 3600.0)  # seconds, after one, two, three… failures in a row
SOON = 600.0  # a longer rest is ended by the timed job
# Seconds, when the pump couldn't look: first as long as the breaker refuses at most (`core.breaker`), then twice as
# long each time, up to the timed job's ten minutes. The database may be gone for days.
LOOK_AGAIN = (10.0, 600.0)
PAGE = 50
UPDATES_KEPT = timedelta(days=30)
DELIVERIES_KEPT = timedelta(days=90)

HINT = "Reply in this thread to go on. A new message starts a new chat."
HINTED_CHATS = 3  # by then they know
FAILED = "{bot} couldn't finish this."
NO_BUDGET = "{bot} stopped: its budget for this month is used up."
NEEDS_A_LOOK = "{bot} isn't sure whether something was done. Please check in BotDesk before it goes on."
AT_ITS_LIMIT = "{bot} stopped at its limit, with what it had. You can let it go on in BotDesk."
NO_COMPUTER = "{bot} works on your computer for this. Open BotDesk there, or choose in BotDesk how it goes on."
ANSWER_NOT_SHOWN = "The answer is in BotDesk."
FILE_NOT_SHOWN = "“{name}” is in BotDesk. It couldn't be sent here."
WITHOUT_BUTTON = 1_000  # added to the number of a sentence that has to be said again without its button


@dataclass
class There:
    """One linked chat, with everything needed to write in it."""

    db: AsyncSession
    channel: Channel
    app: ChannelApp
    account: ChannelAccount
    chat: ChannelChat
    thread: Thread
    access: Access

    @property
    def address(self) -> Address:
        return Address(self.chat.external_chat_id, self.chat.external_thread_id)


Make = Callable[[ChannelDelivery], Awaitable[Text | Card]]


class Outbox:
    def __init__(self, runs: RunManager, *, pace: float) -> None:
        self._runs = runs
        self._pace = pace
        self._vault = CredentialVault.from_settings(runs.settings)
        self._web = runs.settings.web_app_url.rstrip("/")

    async def bring_up_to_date(self, chat_id: uuid.UUID, *, again: uuid.UUID | None = None) -> None:
        """The job. Safe to run twice, and to be killed at any point."""
        async with self._runs.sessionmaker() as db:
            there = await self._open(db, chat_id, now=again is not None)
            if there is None:
                return
            chat = there.chat
            rest: float | None = None
            try:
                if again:
                    await self._approval(there, again)
                await self._what_happened(there)
                rest = await self._working_line(there)
            except Wait as wait:
                await self._rest(there, wait.seconds)
                return
            except (NotSent, MaybeSent, Refused) as error:  # refused: only where nothing else could be done about it
                chat.failures += 1
                seconds = AGAIN[min(chat.failures, len(AGAIN)) - 1]
                if isinstance(error, MaybeSent) and chat.failures == 1:
                    seconds = LOOK_AFTER
                logger.info("Slack isn't up to date yet (%s), again in %.0f s", type(error).__name__, seconds)
                await self._rest(there, seconds)
                return
            except Gone:
                await channel_service.broken(db, there.app.id, channel_service.REMOVED_THERE)
                await self._runs.queue.defer(channel_service.refresh_job(), db=db)
                await db.commit()
                return
            if chat.failures or chat.try_at:
                chat.failures, chat.try_at = 0, None
            if rest is not None:
                job = later_job(chat.id, chat.external_chat_id, utcnow() + timedelta(seconds=rest))
                await self._runs.queue.defer(job, db=db)
            await db.commit()

    async def _open(self, db: AsyncSession, chat_id: uuid.UUID, *, now: bool) -> There | None:
        """`now`: somebody just pressed something there, so it doesn't matter that it's resting after trouble."""
        found = await db.execute(
            select(ChannelChat, ChannelApp, ChannelAccount, Thread, User)
            .join(ChannelApp, ChannelApp.id == ChannelChat.channel_app_id)
            .join(ChannelAccount, ChannelAccount.id == ChannelChat.account_id)
            .join(Thread, Thread.id == ChannelChat.thread_id)
            .join(User, User.id == ChannelAccount.user_id)
            .where(ChannelChat.id == chat_id)
        )
        row = found.first()
        if row is None:
            return None
        chat, app, account, thread, user = row
        resting = chat.try_at is not None and as_utc(chat.try_at) > utcnow() + timedelta(seconds=0.5)
        if app.state != "on" or (resting and not now):
            return None
        member = await organization_service.org_and_role(db, org_id=thread.org_id, user_id=user.id)
        if member is None:  # nothing goes to somebody who left
            return None
        org, role = member
        try:
            channel = self._runs.channels.speak(app)
        except SecretUnreadable:
            await channel_service.broken(db, app.id, channel_service.KEYS_UNREADABLE)
            await db.commit()
            return None
        return There(db, channel, app, account, chat, thread, Access(org=org, user=user, role=role))

    async def _rest(self, there: There, seconds: float) -> None:
        chat, until = there.chat, utcnow() + timedelta(seconds=seconds)
        chat.try_at = until
        if seconds <= SOON:
            await self._runs.queue.defer(later_job(chat.id, chat.external_chat_id, until), db=there.db)
        await there.db.commit()

    # What happened

    async def _what_happened(self, there: There) -> None:
        db, chat = there.db, there.chat
        while True:
            events = list(
                await db.scalars(
                    select(RunEvent)
                    .where(
                        RunEvent.thread_id == chat.thread_id,
                        RunEvent.id > chat.sent_up_to,
                        RunEvent.kind.in_(SHOWN),
                    )
                    .order_by(RunEvent.id)
                    .limit(PAGE)
                )
            )
            for event in events:
                await self._show(there, event)
                chat.sent_up_to = event.id
                await db.commit()
            if len(events) < PAGE:
                return

    async def _show(self, there: There, event: RunEvent) -> None:
        data = event.payload
        match event.kind:
            case "message_saved" if data["message"]["author"]["type"] == "bot":
                await self._message(there, uuid.UUID(data["message"]["id"]))
            case "approval_requested" | "approval_decided" | "approval_opinion":
                await self._approval(there, uuid.UUID(data["approval"]["id"]))
            case "run_failed" if event.run_id:
                await self._ending(there, event.run_id, NO_BUDGET if data.get("code") == "budget" else FAILED)
            case "run_needs_attention" if event.run_id:
                await self._ending(there, event.run_id, NEEDS_A_LOOK)
            case "run_finished" if event.run_id and data.get("code") == "limit":
                await self._ending(there, event.run_id, AT_ITS_LIMIT)
            case _:
                pass

    async def _message(self, there: There, message_id: uuid.UUID) -> None:
        db = there.db
        message = await db.get(Message, message_id, populate_existing=True)
        if message is None or message.author_id is None:
            return
        bot = await db.get(Bot, message.author_id)
        name = bot.name if bot else there.thread.title
        if text := thread_service.text_of(message.parts).strip():
            shown, whole = there.channel.fitting(text)
            hint = HINT if await self._is_new_here(there, message_id) else ""
            what = Text(shown, by=name, hint=hint, everywhere=await self._came_by_itself(db, message_id))
            if not await self._deliver(there, "message", message_id, 0, _always(what)):
                await self._without_formatting(there, message_id, what)
            if not whole:
                await self._file(there, message_id, 0, Document("answer.md", text.encode(), by=name))
        gone = await thread_service.gone_files(db, [message])
        files = [part for part in message.parts if part.get("type") == thread_service.FILE_PART]
        for number, part in enumerate(files, start=1):
            if part["fileId"] in gone or await self._is_sent(there, "file", message_id, number):
                continue
            await self._saved_file(there, message_id, number, uuid.UUID(part["fileId"]), name)
        await thread_service.mark_read(db, there.thread, user_id=there.access.user.id)

    async def _without_formatting(self, there: There, message_id: uuid.UUID, refused: Text) -> None:
        """The words alone, in as many messages as they need: something in the formatting was too much for the app."""
        pieces = there.channel.plain_pieces(refused.text)
        for number, piece in enumerate(pieces, start=1):
            what = Text(piece, by=refused.by, everywhere=refused.everywhere and number == 1, plain=True)
            if not await self._deliver(there, "message", message_id, number, _always(what)):
                break
        else:
            if pieces:
                return
        card = Card(ANSWER_NOT_SHOWN, buttons=[self._open_button(there)])
        await self._deliver(there, "ending", message_id, 0, _always(card.in_words))

    async def _came_by_itself(self, db: AsyncSession, message_id: uuid.UUID) -> bool:
        """An answer nobody just asked for (a follow-up, a routine): it's also shown outside its thread, or it would
        hide in an old one."""
        started_by = await db.scalar(
            select(Message.author_type)
            .join(Run, Run.trigger_message_id == Message.id)
            .where(Run.reply_message_id == message_id)
            .limit(1)
        )
        return started_by == "system"

    async def _is_new_here(self, there: There, message_id: uuid.UUID) -> bool:
        """The first answer in one of their first chats."""
        db, chat = there.db, there.chat
        before = select(ChannelDelivery.id).where(
            ChannelDelivery.chat_id == chat.id,
            ChannelDelivery.subject == "message",
            ChannelDelivery.subject_id != message_id,
        )
        if await db.scalar(before.limit(1)):
            return False
        chats = select(func.count(ChannelChat.id)).where(ChannelChat.account_id == chat.account_id)
        return (await db.scalar(chats) or 0) <= HINTED_CHATS

    async def _saved_file(self, there: There, message_id: uuid.UUID, number: int, file_id: uuid.UUID, by: str) -> None:
        db, settings = there.db, self._runs.settings
        file = await db.get(File, file_id)
        if file is None:
            return
        name = file.path.rsplit("/", 1)[-1]
        try:
            # On a session of its own: loading closes it before a slow read.
            async with self._runs.sessionmaker() as fresh:
                again = await fresh.get(File, file_id)
                if again is None:
                    return
                data = await file_service.load(fresh, again, settings=settings, vault=self._vault)
        except AppError:
            await self._not_shown(there, message_id, number, name)
            return
        await self._file(there, message_id, number, Document(name, data, by=by))

    async def _not_shown(self, there: There, message_id: uuid.UUID, number: int, name: str) -> None:
        card = Card(FILE_NOT_SHOWN.format(name=name), buttons=[self._open_button(there)])
        await self._say(there, message_id, 100 + number, card)

    async def _approval(self, there: There, approval_id: uuid.UUID) -> None:
        may = cards.approvals_on(there.app, there.account)

        async def card(delivery: ChannelDelivery) -> Card:
            made = await cards.build(
                there.db, there.access, self._runs, approval_id, delivery_id=delivery.id, may_approve=may
            )
            if delivery.content_hash == cards.CHANGED and made.buttons:
                return replace(made, lines=[*made.lines, cards.CHANGED])
            return made

        async def in_short(_: ChannelDelivery) -> Text:
            return await cards.in_short(there.db, there.access, self._runs, approval_id)

        try:
            if not await self._deliver(there, "approval", approval_id, 0, card):
                await self._deliver(there, "ending", approval_id, 0, in_short)
        except NotFound:  # not theirs to see
            return

    async def _ending(self, there: There, run_id: uuid.UUID, sentence: str) -> None:
        """One sentence, without the error's details, and the way to where they are."""
        run = await there.db.get(Run, run_id)
        bot = await there.db.get(Bot, run.bot_id) if run else None
        if bot is None:
            return
        card = Card(sentence.format(bot=bot.name), buttons=[self._open_button(there)])
        number = {FAILED: 0, NO_BUDGET: 0, NEEDS_A_LOOK: 1, AT_ITS_LIMIT: 2, NO_COMPUTER: 3}[sentence]
        await self._say(there, run_id, number, card)

    async def _say(self, there: There, subject_id: uuid.UUID, part: int, card: Card) -> None:
        """BotDesk's own sentence, with a button to where it goes on. Refused, it comes without one."""
        if not await self._deliver(there, "ending", subject_id, part, _always(card)):
            await self._deliver(there, "ending", subject_id, WITHOUT_BUTTON + part, _always(card.in_words))

    def _open_button(self, there: There) -> Button:
        return Button("Open in BotDesk", url=f"{self._web}/chat/{there.thread.id}")

    # "Ada is working"

    async def _working_line(self, there: There) -> float | None:
        """Stands there while a bot works, and goes when it's done. Returns when to look again, if nothing else
        happens."""
        db, chat = there.db, there.chat
        run = await db.scalar(
            select(Run)
            .where(Run.thread_id == chat.thread_id, Run.status.in_(WORKING))
            .order_by((Run.status == "running").desc(), Run.created_at)
            .limit(1)
            .execution_options(populate_existing=True)
        )
        standing = list(
            await db.scalars(
                select(ChannelDelivery).where(
                    ChannelDelivery.chat_id == chat.id,
                    ChannelDelivery.subject == "working",
                    ChannelDelivery.state.in_(("sending", "sent")),
                )
            )
        )
        for line in standing:
            if run is None or line.subject_id != run.id:
                await self._take_away(there, line)
        if run is None:
            return None
        if run.status == "waiting_desktop" and await self._computer_is_away(db, run.id):
            await self._ending(there, run.id, NO_COMPUTER)
            return None
        now = utcnow()
        mine = next((line for line in standing if line.subject_id == run.id), None)
        if mine is None:
            waited = (now - as_utc(run.started_at or run.created_at)).total_seconds()
            if waited < WORKING_AFTER:
                return WORKING_AFTER - waited
        elif mine.state == "sent" and (since := (now - as_utc(mine.updated_at)).total_seconds()) < WORKING_CHANGES:
            return WORKING_CHANGES - since
        bot = await db.get(Bot, run.bot_id)
        if bot is None or chat.external_thread_id is None:  # a thread begins with what a bot says, which stays
            return None
        doing = await self._doing(db, run.id)
        line_text = f"{bot.name} is working" + (f": {doing}" if doing else "")
        card = Card(line_text, buttons=[Button("Stop", "stop", str(run.id))])
        number = mine.part if mine else await self._next_part(db, chat.id, "working", run.id)
        await self._deliver(there, "working", run.id, number, _always(card))
        return None

    async def _computer_is_away(self, db: AsyncSession, run_id: uuid.UUID) -> bool:
        reason = await db.scalar(
            select(LocalTurn.waiting_reason).where(LocalTurn.run_id == run_id, LocalTurn.state.in_(OPEN_TURN_STATES))
        )
        return reason in ("offline", "ask")

    async def _doing(self, db: AsyncSession, run_id: uuid.UUID) -> str:
        """What the tool it uses right now is called."""
        tool = await db.scalar(
            select(ToolExecution.tool_name)
            .where(ToolExecution.run_id == run_id, ToolExecution.status == "started")
            .order_by(ToolExecution.created_at.desc())
            .limit(1)
        )
        found = self._runs.registry.get(tool) if tool else None
        return found.spec.title if found else ""

    async def _next_part(self, db: AsyncSession, chat_id: uuid.UUID, subject: Subject, subject_id: uuid.UUID) -> int:
        """A run that went on after a yes gets a line of its own: the one before was taken away."""
        last = await db.scalar(
            select(func.max(ChannelDelivery.part)).where(
                ChannelDelivery.chat_id == chat_id,
                ChannelDelivery.subject == subject,
                ChannelDelivery.subject_id == subject_id,
            )
        )
        return 0 if last is None else last + 1

    async def _take_away(self, there: There, line: ChannelDelivery) -> None:
        await there.db.commit()  # nothing stays open while Slack is asked
        try:
            their_id = line.external_message_id or await there.channel.find(there.address, line.mark, _before(line))
            if their_id:
                await there.channel.take_away(there.address, their_id)
        except Refused as refused:  # an old line that stays is better than a chat that stops here
            logger.info("A line in Slack couldn't be taken away (%s)", refused.code)
        line.state, line.updated_at = "gone", utcnow()
        await there.db.commit()

    # Once

    async def _row(self, there: There, subject: Subject, subject_id: uuid.UUID, part: int) -> ChannelDelivery:
        db, chat = there.db, there.chat
        row = await db.scalar(
            select(ChannelDelivery).where(
                ChannelDelivery.chat_id == chat.id,
                ChannelDelivery.subject == subject,
                ChannelDelivery.subject_id == subject_id,
                ChannelDelivery.part == part,
            )
        )
        if row is None:
            row = ChannelDelivery(
                id=uuid.uuid4(),
                chat_id=chat.id,
                subject=subject,
                subject_id=subject_id,
                part=part,
                mark=channel_service.new_mark(),
                content_hash="",
                state="sending",
                attempt=0,
            )
            db.add(row)
        return row

    async def _is_sent(self, there: There, subject: Subject, subject_id: uuid.UUID, part: int) -> bool:
        state = await there.db.scalar(
            select(ChannelDelivery.state).where(
                ChannelDelivery.chat_id == there.chat.id,
                ChannelDelivery.subject == subject,
                ChannelDelivery.subject_id == subject_id,
                ChannelDelivery.part == part,
            )
        )
        return state in ("sent", "refused")

    async def _deliver(self, there: There, subject: Subject, subject_id: uuid.UUID, part: int, make: Make) -> bool:
        """Sends it, or changes what stands there when it reads differently now. False: the app refused it, now or
        before, so somebody has to say it differently."""
        db, chat, channel = there.db, there.chat, there.channel
        row = await self._row(there, subject, subject_id, part)
        if row.state in ("gone", "refused"):
            return row.state == "gone"
        what = await make(row)
        content = _hash(what)
        if row.state == "sent":
            if row.content_hash != content and row.external_message_id:
                try:
                    await channel.edit(there.address, row.external_message_id, what)
                except Refused as refused:  # they deleted it, or it can't be changed any more
                    logger.info("A message in Slack stays as it is (%s)", refused.code)
            row.content_hash, row.updated_at = content, utcnow()
            await db.commit()
            return True
        their_id = await self._look(there, row) if row.attempt else None
        if their_id is None:
            row.attempt += 1
            row.content_hash = content
            await db.commit()  # from here on we know that it may have gone out
            try:
                their_id = await channel.send(there.address, what, row.mark)
            except Refused as refused:
                logger.warning("Slack refused a message (%s)", refused.code)
                row.state, row.updated_at = "refused", utcnow()
                await db.commit()
                return False
            except NotSent:
                row.attempt -= 1  # it surely didn't: nothing to look for
                await db.commit()
                raise
        row.state, row.external_message_id, row.updated_at = "sent", their_id, utcnow()
        self._opens_the_thread(chat, their_id)
        await db.commit()
        await asyncio.sleep(self._pace)
        return True

    async def _file(self, there: There, message_id: uuid.UUID, part: int, document: Document) -> None:
        """Handed over first, which shows nothing and can be repeated; then shown, which works once."""
        db, channel = there.db, there.channel
        row = await self._row(there, "file", message_id, part)
        if row.state != "sending":
            return
        shown_before = row.external_file_id if row.attempt else None  # maybe: nobody knows
        their_id = await self._look(there, row, shown_before) if shown_before else None
        if their_id is None:
            try:
                if row.external_file_id is None:
                    row.external_file_id = (await channel.hand_over(document)).file_id
                row.attempt += 1
                await db.commit()
                await channel.finish(there.address, Upload(row.external_file_id), document)
            except Refused as refused:
                # A file is finished once, so a no can also mean that the try before did it, a moment ago.
                their_id = await self._look(there, row, shown_before) if shown_before else None
                if their_id is None:
                    logger.warning("Slack refused a file (%s)", refused.code)
                    # First the sentence, which may have to be tried again: nobody looks at a refused file twice.
                    await self._not_shown(there, message_id, part, document.name)
                    row.state, row.updated_at = "refused", utcnow()
                    await db.commit()
                    return
        row.state, row.external_message_id, row.updated_at = "sent", their_id, utcnow()
        await db.commit()
        await asyncio.sleep(self._pace)

    async def _look(self, there: There, row: ChannelDelivery, mark: str | None = None) -> str | None:
        """An earlier try may have worked. When even looking fails for an hour, it counts as not there."""
        await there.db.commit()  # nothing stays open while Slack is asked
        try:
            return await there.channel.find(there.address, mark or row.mark, _before(row))
        except (Gone, Wait):
            raise
        except ChannelError:
            if utcnow() - as_utc(row.updated_at) < LOOK_FOR:
                raise
            return None

    @staticmethod
    def _opens_the_thread(chat: ChannelChat, their_id: str) -> None:
        """A chat that began here (a routine's) has no thread there yet: its first message is where one starts."""
        if chat.external_thread_id is None:
            chat.external_thread_id = their_id


def _always(what: Text | Card) -> Make:
    async def made(_: ChannelDelivery) -> Text | Card:
        return what

    return made


def _before(row: ChannelDelivery) -> datetime:
    """Their clock may be a little behind ours."""
    return as_utc(row.created_at) - timedelta(minutes=5)


def _hash(what: Text | Card) -> str:
    """Of what a person reads: a hint or a button's value that's different now is no reason to change it."""
    if isinstance(what, Text):
        said = [what.text]
    else:
        fields = [part for each in what.fields for part in (each.name, each.value)]
        said = [what.title, *fields, *what.lines, *(each.label for each in what.buttons)]
    return hashlib.sha256(json.dumps(said, ensure_ascii=False).encode()).hexdigest()


# Timed


def _behind() -> ColumnElement[bool]:
    return exists().where(
        RunEvent.thread_id == ChannelChat.thread_id,
        RunEvent.id > ChannelChat.sent_up_to,
        RunEvent.kind.in_(SHOWN),
    )


async def due(db: AsyncSession, now: datetime) -> list[tuple[uuid.UUID, str]]:
    """Chats somebody has to bring up to date now: a wake-up got lost, or a rest after trouble is over."""
    rows = await db.execute(
        select(ChannelChat.id, ChannelChat.external_chat_id)
        .join(ChannelApp, ChannelApp.id == ChannelChat.channel_app_id)
        .where(
            ChannelApp.state == "on",
            or_(ChannelChat.try_at.is_(None), ChannelChat.try_at <= now),
            or_(ChannelChat.try_at.is_not(None), _behind()),
        )
        .order_by(ChannelChat.last_used_at.desc())
        .limit(200)
    )
    return [(chat_id, conversation) for chat_id, conversation in rows]


async def next_due(db: AsyncSession, after: datetime) -> datetime | None:
    """When the next rest after trouble is over. What got lost while a worker was there (`_behind`) has no time of its
    own, and throwing old rows away can wait."""
    soonest = await db.scalar(
        select(func.min(ChannelChat.try_at))
        .join(ChannelApp, ChannelApp.id == ChannelChat.channel_app_id)
        .where(ChannelApp.state == "on", ChannelChat.try_at > after)
    )
    return as_utc(soonest) if soonest else None


async def catch_up(runs: RunManager, now: datetime) -> None:
    """Every ten minutes, and when this process may have missed something. Where no organization uses Slack it asks the
    database nothing."""
    if runs.channels.in_use is False or runs.settings.worker_sleeps:
        return
    async with runs.sessionmaker() as db:
        for chat_id, conversation in await due(db, now):
            await runs.queue.defer(send_job(chat_id, conversation), db=db)
        if runs.channels.pruned_at is None or now - runs.channels.pruned_at > timedelta(hours=1):
            runs.channels.pruned_at = now
            await db.execute(delete(ChannelUpdate).where(ChannelUpdate.created_at < now - UPDATES_KEPT))
            await db.execute(delete(ChannelDelivery).where(ChannelDelivery.created_at < now - DELIVERIES_KEPT))
        await db.commit()


# Woken


class Pump:
    """Hears the event bus and wakes the job for linked chats. Everything it misses, `catch_up` finds: at the start,
    after the connection behind the bus was gone, soon after a look of its own failed, and every ten minutes. Deaf
    while no organization uses Slack."""

    def __init__(self, runs: RunManager, *, gather_seconds: float = 0.5) -> None:
        self._runs = runs
        self._gather = gather_seconds
        self._heard: set[uuid.UUID] = set()
        self._may_have_missed = False
        self._wake = asyncio.Event()
        # Chats that aren't linked never become so: a chat is linked when it begins.
        self._not_linked: dict[uuid.UUID, float] = {}
        self._seen: dict[uuid.UUID, int] = {}

    def hear(self, thread_id: uuid.UUID) -> None:
        if self._runs.channels.in_use is not False and thread_id not in self._not_linked:
            self._heard.add(thread_id)
            self._wake.set()

    def missed(self) -> None:
        self._may_have_missed = True
        self._wake.set()

    async def run(self) -> None:
        await self._runs.channels.used.wait()  # until then nobody has the bus open a connection for us
        with self._runs.bus.hear_all(self.hear, self.missed):
            self.missed()  # whatever was left when this process started
            again: float | None = None  # after a look that failed: when to look without being told
            while True:
                if await self._news(again):
                    again = None  # news comes from a database that's there
                await asyncio.sleep(self._gather)  # a bot's words come several times a second
                self._wake.clear()
                try:
                    if self._may_have_missed:
                        self._may_have_missed = False
                        await catch_up(self._runs, utcnow())
                    await self.wake_jobs()
                    again = None
                except Exception as error:
                    self._may_have_missed = True  # what it had heard is forgotten by now
                    again = min(again * 2, LOOK_AGAIN[1]) if again else LOOK_AGAIN[0]
                    why = type(error).__name__
                    logger.warning("Slack wasn't told about something new (%s), again in %.0f s", why, again)

    async def _news(self, within: float | None) -> bool:
        """Whether the bus tells something within so many seconds."""
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(within):
                return await self._wake.wait()
        return False

    async def wake_jobs(self) -> None:
        heard, self._heard = self._heard, set()
        if not heard:
            return
        async with self._runs.sessionmaker() as db:
            rows = await db.execute(
                select(ChannelChat.thread_id, ChannelChat.id, ChannelChat.external_chat_id, func.max(RunEvent.id))
                .outerjoin(
                    RunEvent,
                    and_(
                        RunEvent.thread_id == ChannelChat.thread_id,
                        RunEvent.id > ChannelChat.sent_up_to,
                        RunEvent.kind.in_((*SHOWN, "tool_started")),
                    ),
                )
                .where(ChannelChat.thread_id.in_(heard))
                .group_by(ChannelChat.thread_id, ChannelChat.id, ChannelChat.external_chat_id)
            )
            linked: set[uuid.UUID] = set()
            for thread_id, chat_id, conversation, newest in rows.all():
                linked.add(thread_id)
                if newest and newest > self._seen.get(thread_id, 0):
                    self._seen[thread_id] = newest
                    await self._runs.queue.defer(send_job(chat_id, conversation), db=db)
            await db.commit()
        self._forget_old()
        for thread_id in heard - linked:
            self._not_linked[thread_id] = time.monotonic()

    def _forget_old(self) -> None:
        for kept in (self._not_linked, self._seen):
            while len(kept) > 10_000:
                kept.pop(next(iter(kept)))
