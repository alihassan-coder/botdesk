"""When a timed task says it's needed next (`next_due`, ADR 0061) is when its own query first finds something: nothing a
moment before, something a moment after. If the two drift apart, a server whose worker sleeps does things too late."""

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import Base, utcnow
from src.jobs.queue import JobEnv
from src.jobs.tasks import JOBS
from src.models import (
    Approval,
    Bot,
    BotComputer,
    BotTool,
    FollowUp,
    LocalTurn,
    Membership,
    Routine,
    Run,
    Task,
    TriggerSubscription,
    User,
)
from src.services import (
    approval_service,
    away_service,
    follow_up_service,
    local_turn_core,
    local_turn_waits,
    routine_service,
    task_service,
)
from tests.conftest import FakeEmailSender, Postgres
from tests.tools.test_approvals_postgres import SEND, _chat, _paused_on_approval

pytestmark = pytest.mark.postgres

MOMENT = timedelta(seconds=1)
Finds = Callable[[AsyncSession, datetime], Awaitable[Any]]


@dataclass
class World:
    """One bot in one chat, whose run waits for an approval."""

    env: JobEnv
    run: Run

    async def save(self, *rows: Base) -> None:
        async with self.env.sessionmaker() as db:
            db.add_all(rows)
            await db.commit()

    async def change(self, row: Any, **values: Any) -> None:
        async with self.env.sessionmaker() as db:
            await db.execute(update(row).values(**values))
            await db.commit()

    async def next(self, task: str, after: datetime) -> datetime | None:
        next_due = JOBS.tasks[task].next_due
        assert next_due is not None
        async with self.env.sessionmaker() as db:
            return await next_due(self.env, db, after)

    async def agrees(self, task: str, due: datetime, finds: Finds) -> None:
        assert await self.next(task, due - timedelta(hours=1)) == due
        async with self.env.sessionmaker() as db:
            assert not await finds(db, due - MOMENT)
            assert await finds(db, due + MOMENT)
        assert await self.next(task, due) != due  # it was looked for, and tried


@pytest.fixture
async def world(pg: Postgres) -> World:
    _org, thread = await _chat(pg.client)
    await _paused_on_approval(pg, thread, SEND)
    settings = pg.runs.settings.model_copy(
        update={"brevo_api_key": SecretStr("test-brevo-key-not-real-1234"), "email_from_address": "hello@botdesk.test"}
    )
    env = JobEnv(pg.runs, pg.runs.queue, pg.runs.sessionmaker, settings, FakeEmailSender)
    async with env.sessionmaker() as db:
        return World(env, (await db.scalars(select(Run))).one())


async def test_an_approval(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    def at(moment: datetime) -> None:
        monkeypatch.setattr(approval_service, "utcnow", lambda: moment)

    async def expired(db: AsyncSession, moment: datetime) -> Any:
        at(moment)
        return await approval_service.overdue(db)

    async def to_remind(db: AsyncSession, moment: datetime) -> Any:
        at(moment)
        return await approval_service.due_reminders(db, hours=world.env.settings.approval_reminder_hours)

    async with world.env.sessionmaker() as db:
        approval = (await db.scalars(select(Approval))).one()
    reminder = approval.created_at + timedelta(hours=world.env.settings.approval_reminder_hours)
    await world.agrees("expire_approvals", approval.expires_at, expired)
    await world.agrees("remind_approvals", reminder, to_remind)
    await world.change(Approval, status="approved")
    assert await world.next("expire_approvals", utcnow()) is None
    assert await world.next("remind_approvals", utcnow()) is None


async def test_a_routine_a_follow_up_and_a_task(world: World) -> None:
    run, due = world.run, utcnow() + timedelta(hours=5)
    whose: dict[str, Any] = {"org_id": run.org_id, "bot_id": run.bot_id}
    words = {"instructions": "Read it.", "timezone": "UTC"}
    await world.save(
        Routine(**whose, **words, name="News", cron="0 9 * * *", next_run_at=due),
        FollowUp(
            **whose,
            **words,
            thread_id=run.thread_id,
            requester_id=run.requester_id,
            title="Look again",
            due_at=due,
            chain_id=uuid.uuid4(),
            most_times=1,
            security_level="ask-before-acting",
            set_key="call-1",
        ),
        Task(
            org_id=run.org_id,
            thread_id=run.thread_id,
            parent_run_id=run.id,
            tool_call_id="call-1",
            task="Look",
            deadline_at=due,
        ),
    )
    await world.agrees("fire_routines", due, routine_service.due)
    await world.agrees("fire_follow_ups", due, follow_up_service.due)
    await world.agrees("expire_tasks", due, lambda db, moment: task_service.overdue(db, now=moment))

    await world.change(Routine, enabled=False)
    await world.change(FollowUp, status="cancelled")
    await world.change(Task, status="done")
    for task in ("fire_routines", "fire_follow_ups", "expire_tasks"):
        assert await world.next(task, utcnow()) is None


async def test_the_daily_email(world: World) -> None:
    due = (utcnow() + timedelta(hours=2)).replace(second=0, microsecond=0)
    assert await world.next("send_away_emails", utcnow()) is None  # nobody asked for one
    async with world.env.sessionmaker() as db:
        email = (await db.scalars(select(User.email))).one()
    asked: dict[str, Any] = {"daily_email_minute": due.hour * 60 + due.minute, "daily_email_address": email}
    await world.change(Membership, **asked, daily_email_handled_at=due - timedelta(days=1))
    await world.agrees("send_away_emails", due, away_service.emails_due)

    await world.change(Membership, daily_email_handled_at=due)
    assert await world.next("send_away_emails", due - timedelta(hours=1)) == due + timedelta(days=1)


async def test_an_idle_computer(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    computers = world.env.runs.computers

    async def stopped(*_: Any) -> None: ...

    monkeypatch.setattr(computers, "_stop_at_orgo", stopped)
    used = utcnow()
    computer = BotComputer(org_id=world.run.org_id, bot_id=world.run.bot_id, provider="orgo", name="botdesk-scout")
    computer.remote_id, computer.status, computer.last_used_at = "orgo-1", "running", used
    await world.save(computer)
    due = used + timedelta(minutes=world.env.settings.computer_idle_minutes)
    await world.agrees("stop_idle_computers", due, lambda _db, moment: computers.stop_idle(moment))


async def test_mail_is_asked_for_every_hour_while_somebody_waits_for_it(world: World) -> None:
    assert await world.next("poll_triggers", utcnow()) is None
    run = world.run
    binding = BotTool(id=uuid.uuid4(), org_id=run.org_id, bot_id=run.bot_id, plugin_id="gmail")
    await world.save(binding)
    whose = {"org_id": run.org_id, "binding_id": binding.id, "subscriber_id": run.requester_id}
    await world.save(TriggerSubscription(**whose, trigger="new_email"))
    due = await world.next("poll_triggers", utcnow())
    assert due is not None
    assert timedelta(minutes=59) < due - utcnow() <= timedelta(minutes=60)


NOW = utcnow().replace(microsecond=0)
HOUR = timedelta(hours=1)
NOT_TAKEN = timedelta(seconds=300)
OFFLINE = timedelta(hours=24)


@pytest.mark.parametrize(
    ("turn", "backup", "wait"),  # no wait: it works, and says so, until it has worked for too long
    [
        ({"state": "queued"}, False, NOT_TAKEN),
        ({"state": "queued", "waiting_reason": "offline", "waiting_since": NOW}, False, OFFLINE),
        ({"state": "queued", "waiting_reason": "offline", "waiting_since": NOW}, True, NOT_TAKEN),
        ({"state": "queued", "waiting_reason": "resumed", "resume_at": NOW + HOUR}, True, HOUR + NOT_TAKEN),
        ({"state": "working", "started_at": NOW, "last_event_at": NOW + 3 * HOUR}, False, None),
        ({"state": "working", "started_at": NOW}, False, timedelta(seconds=120)),
        ({"state": "interrupted", "waiting_since": NOW}, False, OFFLINE),
        ({"state": "interrupted", "waiting_since": NOW}, True, NOT_TAKEN),
        ({"state": "waiting_limit", "waiting_reason": "limit", "resume_at": NOW + 3 * HOUR}, False, 3 * HOUR),
        (
            {"state": "waiting_limit", "waiting_reason": "ask", "waiting_since": NOW, "resume_at": NOW + 3 * HOUR},
            False,
            72 * HOUR,
        ),
    ],
)
async def test_a_local_turn(world: World, turn: dict[str, Any], backup: bool, wait: timedelta | None) -> None:
    row, settings = await _turn(world, **turn), world.env.settings
    if backup:
        await world.change(Bot, backup_model_id="openai/test")

    async def finds(db: AsyncSession, moment: datetime) -> bool:
        return row.id in await local_turn_waits.due(db, settings, moment)

    due = NOW + (wait or local_turn_core.most_work(settings))
    await world.agrees("expire_local_turns", due, finds)


async def test_a_local_turn_that_waits_for_a_person_has_no_clock(world: World) -> None:
    await _turn(world, state="parked", waiting_since=NOW)
    assert await world.next("expire_local_turns", NOW) is None


async def _turn(world: World, **values: Any) -> LocalTurn:
    run = world.run
    row = LocalTurn(
        id=uuid.uuid4(),
        org_id=run.org_id,
        run_id=run.id,
        thread_id=run.thread_id,
        bot_id=run.bot_id,
        requester_id=run.requester_id,
        agent="claude-code",
        model="test",
        instructions="",
        prompt="Hi",
        reply_message_id=uuid.uuid4(),
        created_at=NOW,
        **values,
    )
    await world.save(row)
    return row
