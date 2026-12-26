"""An organization that uses Slack, for tests: its app with a pretend Slack behind it, and people who write there.

On the in-memory database bots don't answer by themselves here; `bot_says` writes what one would have."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.channels.base import Envelope
from src.channels.inbox import Inbox
from src.channels.outbox import Pump
from src.core.config import Settings
from src.core.database import Base, create_engine, utcnow
from src.models import Approval, ChannelApp, ChannelChat, File, Message, Run, Thread, ToolExecution
from src.runtime.runner import RunManager
from src.services import run_event_service
from src.services.thread_service import file_part, message_out, text_part
from src.services.tool_execution_service import args_hash
from tests.conftest import TEST_SETTINGS, FakeProviders, api_client, sign_up
from tests.support.slack_fake import APP_KEY, BOT_KEY, FakeSlack, labels, until

SARA = "U0SARA"
KEYS = {"botKey": BOT_KEY, "appKey": APP_KEY}

Json = dict[str, Any]


@dataclass
class SlackOffice:
    app: FastAPI
    client: httpx.AsyncClient
    slack: FakeSlack
    me: Json
    providers: FakeProviders
    bots: dict[str, Json] = field(default_factory=dict)
    greeted: int = 0
    live: bool = False

    def __post_init__(self) -> None:
        """Not on a line yet: `deliver` puts everything through this door itself."""
        self.door = Inbox(self.runs)
        self.pump = Pump(self.runs)

    @property
    def runs(self) -> RunManager:
        runs: RunManager = self.app.state.runs
        return runs

    @property
    def db(self) -> async_sessionmaker[AsyncSession]:
        return self.runs.sessionmaker

    @property
    def org_id(self) -> str:
        return str(self.me["organizations"][0]["id"])

    @property
    def org(self) -> str:
        return f"/api/v1/orgs/{self.org_id}"

    async def hire(self, name: str, **extra: Any) -> Json:
        response = await self.client.post(f"{self.org}/bots", json={"name": name, **extra})
        assert response.status_code == 201, response.text
        self.bots[name] = response.json()
        return self.bots[name]

    async def set_up(self) -> None:
        response = await self.client.put(f"{self.org}/slack", json=KEYS)
        assert response.status_code == 200, response.text
        await self.idle()
        if self.live:
            await until(lambda: any(not line.closed for line in self.slack.lines))

    async def app_id(self) -> uuid.UUID:
        async with self.app.state.sessionmaker() as db:
            app_id: uuid.UUID = (await db.scalars(select(ChannelApp.id))).one()
            return app_id

    async def deliver(self, envelope: Json) -> None:
        """One delivery through the door, and everything it set off. `live`: it went down the line already."""
        if self.live:
            await until(lambda: envelope["envelope_id"] in self.slack.confirmed)
            await self.idle()
            return
        await self.door.receive(Envelope(await self.app_id(), envelope["type"], envelope["payload"]))
        await self.idle()

    async def says(self, text: str, *, user: str = SARA, thread: str | None = None, **extra: Any) -> Json:
        message = self.slack.says(user, text, thread=thread, **extra)
        await self.deliver(self.slack.sent[-1])
        return message

    async def presses(self, button: str, *, user: str = SARA, on: Json | None = None, **extra: Any) -> None:
        """The newest message with this button, unless `on` says which."""
        message = on or next(each for each in reversed(self.slack.ours(user)) if button in labels(each))
        await self.deliver(self.slack.presses(user, message, button, **extra))

    async def connect(self, user: str = SARA, client: httpx.AsyncClient | None = None) -> None:
        """Settings → Connect, the code sent in Slack, and Yes."""
        code = (await (client or self.client).post(f"{self.org}/slack/me/code")).json()["message"]
        await self.says(code, user=user)
        await self.presses("Yes, that's me", user=user)
        self.greeted = len(self.slack.ours(SARA))

    def since(self) -> list[Json]:
        """What Sara got since she connected."""
        return self.slack.ours(SARA)[self.greeted :]

    async def idle(self) -> None:
        await self.runs.wait_until_idle()

    async def catch_up(self) -> None:
        """What the pump does by itself in a real server."""
        async with self.app.state.sessionmaker() as db:
            for thread_id in await db.scalars(select(ChannelChat.thread_id)):
                self.pump.hear(thread_id)
        self.pump._seen.clear()
        await self.pump.wake_jobs()
        await self.idle()

    # What happens in BotDesk

    async def threads(self) -> list[Json]:
        found: list[Json] = (await self.client.get(f"{self.org}/threads")).json()
        return found

    async def slack_threads(self) -> list[Json]:
        return [each for each in await self.threads() if each["beganIn"] == "slack"]

    async def messages(self, thread_id: str) -> list[Json]:
        found: list[Json] = (await self.client.get(f"{self.org}/threads/{thread_id}/messages")).json()
        return found

    async def bot_says(
        self,
        thread_id: str,
        text: str,
        *,
        bot: str = "Ada",
        files: list[Json] | None = None,
        by_itself: bool = False,
        catch_up: bool = True,
    ) -> uuid.UUID:
        """What a finished run leaves: its message, and the event that says so. The chat's open runs end with it."""
        async with self.app.state.sessionmaker() as db:
            thread = await db.get(Thread, uuid.UUID(thread_id))
            assert thread is not None
            bot_id = uuid.UUID(self.bots[bot]["id"])
            parts = [text_part(text)] if text else []
            parts += files or []
            message = Message(
                org_id=thread.org_id, thread_id=thread.id, author_type="bot", author_id=bot_id, parts=parts
            )
            db.add(message)
            await db.flush()
            if by_itself:
                cause = Message(
                    org_id=thread.org_id,
                    thread_id=thread.id,
                    author_type="system",
                    author_id=None,
                    parts=[text_part("A follow-up")],
                )
                db.add(cause)
                await db.flush()
                db.add(
                    Run(
                        org_id=thread.org_id,
                        bot_id=bot_id,
                        thread_id=thread.id,
                        trigger_message_id=cause.id,
                        reply_message_id=message.id,
                        status="succeeded",
                        max_steps=5,
                        max_seconds=60,
                    )
                )
            for run in await db.scalars(select(Run).where(Run.thread_id == thread.id, Run.status == "queued")):
                run.status = "succeeded"
            out = message_out(message).model_dump(mode="json", by_alias=True)
            run_event_service.add_event(
                db,
                org_id=thread.org_id,
                thread_id=thread.id,
                run_id=None,
                kind="message_saved",
                data={"message": out},
            )
            await db.commit()
            message_id = message.id
        await self._told(thread_id, catch_up)
        return message_id

    async def makes_file(self, name: str, data: bytes, *, bot: str = "Ada") -> Json:
        """A file in this bot's folder, as the part of a message that shows it."""
        form = {"botId": self.bots[bot]["id"]}
        response = await self.client.post(f"{self.org}/files", data=form, files={"file": (name, data)})
        assert response.status_code == 201, response.text
        async with self.db() as db:
            file = await db.get(File, uuid.UUID(response.json()["id"]))
            assert file is not None
            return file_part(file)

    async def tells(
        self, thread_id: str, kind: str, data: Json, *, run_id: uuid.UUID | None = None, catch_up: bool = True
    ) -> None:
        """An event a run would write, and the outbox catching up with it."""
        async with self.db() as db:
            thread = await db.get(Thread, uuid.UUID(thread_id))
            assert thread is not None
            run_event_service.add_event(
                db, org_id=thread.org_id, thread_id=thread.id, run_id=run_id, kind=kind, data=data
            )
            await db.commit()
        await self._told(thread_id, catch_up)

    async def _told(self, thread_id: str, catch_up: bool) -> None:
        """What `RunReporter` does after it saved an event."""
        self.runs.bus.announce(uuid.UUID(thread_id))
        if catch_up:
            await self.catch_up()

    async def run_of(self, thread_id: str) -> uuid.UUID:
        """The newest run in this chat."""
        async with self.db() as db:
            query = select(Run.id).where(Run.thread_id == uuid.UUID(thread_id)).order_by(Run.created_at.desc())
            run_id: uuid.UUID = (await db.scalars(query)).first() or uuid.UUID(int=0)
            return run_id

    async def run_becomes(self, run_id: uuid.UUID, status: str, **values: Any) -> None:
        async with self.db() as db:
            await db.execute(update(Run).where(Run.id == run_id).values(status=status, **values))
            await db.commit()

    async def asks(
        self,
        thread_id: str,
        *,
        tool: str = "demo.send_email",
        risk: str = "external-send",
        title: str = "Send an email",
        args: Json | None = None,
        catch_up: bool = True,
        **extra: Any,
    ) -> uuid.UUID:
        """The bot asks for a yes, and its card is in Slack."""
        run_id = await self.run_of(thread_id)
        await self.run_becomes(run_id, "waiting_approval")
        args = args or {"to": "omar@acme.dev", "subject": "Tuesday", "body": "Hi Omar, Tuesday at 10 works. Sara"}
        async with self.db() as db:
            run = await db.get(Run, run_id)
            assert run is not None
            call = ToolExecution(
                id=uuid.uuid4(),
                org_id=run.org_id,
                run_id=run.id,
                tool_call_id=uuid.uuid4().hex,
                tool_name=tool,
                status="waiting_approval",
                risk=risk,
                args=args,
                args_hash=args_hash(args),
            )
            db.add(call)
            await db.flush()
            approval = Approval(
                id=uuid.uuid4(),
                org_id=run.org_id,
                run_id=run.id,
                thread_id=run.thread_id,
                bot_id=run.bot_id,
                tool_execution_id=call.id,
                tool_name=tool,
                risk=risk,
                title=title,
                summary=f"{title} to omar@acme.dev",
                reason=f"level=Ask before acting · risk={risk} · tainted=no → ask",
                args=args,
                **{"expires_at": utcnow() + timedelta(hours=20), **extra},
            )
            db.add(approval)
            await db.commit()
        about = {"approval": {"id": str(approval.id)}}
        await self.tells(thread_id, "approval_requested", about, run_id=run_id, catch_up=catch_up)
        return approval.id

    async def approval(self, approval_id: uuid.UUID) -> Approval:
        async with self.db() as db:
            found = await db.get(Approval, approval_id)
            assert found is not None
            return found


@asynccontextmanager
async def slack_office(
    settings: Settings = TEST_SETTINGS, *, connected: bool = True, set_up: bool = True, live: bool = False
) -> AsyncIterator[SlackOffice]:
    """Acme with Ada and Max, and Sara, its owner."""
    providers = FakeProviders()
    async with api_client(settings, providers) as (app, client):
        slack = FakeSlack()
        runs: RunManager = app.state.runs
        runs.channels.slack.transport = slack.transport
        runs.channels.connect = slack.connect
        runs.channels.pace = 0
        me = await sign_up(client, "Sara Khan", "sara@acme.dev")
        office = SlackOffice(app, client, slack, me, providers, live=live)
        await office.hire("Ada")
        await office.hire("Max")
        if set_up:
            await office.set_up()
        if set_up and connected:
            await office.connect()
        yield office


@asynccontextmanager
async def live_office(folder: Path, **extra: Any) -> AsyncIterator[SlackOffice]:
    """The same with everything a real server has going: the listener, the pump and the clock. On a file, since the
    in-memory database has one connection for all of them."""
    settings = TEST_SETTINGS.model_copy(update={"database_url": f"sqlite+aiosqlite:///{folder.as_posix()}/slack.db"})
    engine = create_engine(settings.sqlalchemy_url)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    await engine.dispose()
    before = asyncio.all_tasks()
    async with slack_office(settings, live=True, **extra) as office:
        yield office
    left = asyncio.all_tasks() - before
    assert not left, "This goes on after the server ended."
