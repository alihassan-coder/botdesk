"""When a timed task says it's needed next (`next_due`, ADR 0061) is when it first does something: nothing a moment
before, something a moment after. The task itself is run here, not only its query. If the two drift apart, a server
whose worker sleeps does things too late."""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import inspect, select, update

from src.core.database import Base, utcnow
from src.jobs import tasks
from src.jobs.queue import Job, JobEnv
from src.jobs.tasks import JOBS
from src.models import (
    Approval,
    Bot,
    BotComputer,
    BotTool,
    ChannelAccount,
    ChannelApp,
    ChannelChat,
    FollowUp,
    LocalTurn,
    Membership,
    Routine,
    Run,
    Task,
    ToolExecution,
    TriggerSubscription,
    User,
)
from src.runtime.runner import SETTLE_LOCAL_TURN
from src.services import approval_service, local_tool_service, task_service
from src.services.local_turn_record import MAX_STEPS
from src.services.local_turn_service import botdesk_call_id
from tests.conftest import FakeEmailSender, Postgres
from tests.tools.test_approvals_postgres import SEND, _chat, _paused_on_approval

pytestmark = pytest.mark.postgres

MOMENT = timedelta(seconds=1)
MINUTE, HOUR = timedelta(minutes=1), timedelta(hours=1)
CLOCKS = (tasks, approval_service, task_service, local_tool_service)  # whose tasks read the time themselves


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

    async def look(self, row: Base) -> dict[str, Any]:
        """The row as it is in the database now."""
        async with self.env.sessionmaker() as db:
            found = await db.get_one(type(row), inspect(row).identity)
            return {column.key: getattr(found, column.key) for column in inspect(type(row)).column_attrs}

    async def put_back(self, row: Base, was: dict[str, Any]) -> None:
        async with self.env.sessionmaker() as db:
            found = await db.get_one(type(row), inspect(row).identity)
            for name, value in was.items():
                setattr(found, name, value)
            await db.commit()

    async def do(self, task: str, moment: datetime) -> None:
        """The task as it runs at that time, and what it hands on to be done right after."""
        handed_on: list[uuid.UUID] = []

        async def settle_later(_db: Any, turn_id: uuid.UUID) -> None:
            handed_on.append(turn_id)

        with pytest.MonkeyPatch.context() as at:
            for module in CLOCKS:
                at.setattr(module, "utcnow", lambda: moment)
            at.setattr(self.env.runs, "settle_local_turn", settle_later)
            await JOBS.tasks[task].handler(self.env, timestamp=int(moment.timestamp()))
            for turn_id in handed_on:
                await JOBS.tasks[SETTLE_LOCAL_TURN].handler(self.env, turn_id=str(turn_id))

    async def agrees(self, task: str, due: datetime, row: Base) -> None:
        """`row`: what the task changes when it does something."""
        assert await self.next(task, due - HOUR) == due
        assert await self.next(task, due) != due  # it was looked for, and tried
        before = await self.look(row)
        await self.do(task, due - MOMENT)
        assert await self.look(row) == before
        await self.do(task, due + MOMENT)
        assert await self.look(row) != before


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


async def test_an_approval(world: World) -> None:
    async with world.env.sessionmaker() as db:
        approval = (await db.scalars(select(Approval))).one()
    reminder = approval.created_at + timedelta(hours=world.env.settings.approval_reminder_hours)
    await world.agrees("remind_approvals", reminder, approval)
    await world.agrees("expire_approvals", approval.expires_at, approval)
    assert await world.next("expire_approvals", utcnow()) is None
    assert await world.next("remind_approvals", utcnow()) is None


async def test_a_routine_a_follow_up_and_a_task(world: World) -> None:
    run, due = world.run, utcnow() + timedelta(hours=5)
    whose: dict[str, Any] = {"org_id": run.org_id, "bot_id": run.bot_id}
    words = {"instructions": "Read it.", "timezone": "UTC"}
    routine = Routine(**whose, **words, created_by=run.requester_id, name="News", cron="0 9 * * *", next_run_at=due)
    follow_up = FollowUp(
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
    )
    task = Task(
        org_id=run.org_id,
        thread_id=run.thread_id,
        parent_run_id=run.id,
        tool_call_id="call-1",
        task="Look",
        deadline_at=due,
    )
    await world.save(routine, follow_up, task)
    await world.agrees("expire_tasks", due, task)
    await world.agrees("fire_follow_ups", due, follow_up)
    await world.agrees("fire_routines", due, routine)

    await world.change(Routine, enabled=False)
    for name in ("fire_routines", "fire_follow_ups", "expire_tasks"):
        assert await world.next(name, utcnow()) is None


async def test_the_daily_email(world: World) -> None:
    due = (utcnow() + timedelta(hours=2)).replace(second=0, microsecond=0)
    assert await world.next("send_away_emails", utcnow()) is None  # nobody asked for one
    async with world.env.sessionmaker() as db:
        email = (await db.scalars(select(User.email))).one()
        member = (await db.scalars(select(Membership))).one()
    asked: dict[str, Any] = {"daily_email_minute": due.hour * 60 + due.minute, "daily_email_address": email}
    await world.change(Membership, **asked, daily_email_handled_at=due - timedelta(days=1))
    await world.agrees("send_away_emails", due, member)

    await world.change(Membership, daily_email_handled_at=due)
    assert await world.next("send_away_emails", due - timedelta(hours=1)) == due + timedelta(days=1)


async def test_a_slack_chat_that_rests_after_trouble(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """Nothing else in Slack's tables has a time of its own: a code that ran out is refused when it's used, old rows
    are thrown away whenever the task runs, and a file is asked for again by a job for later."""
    due, run = utcnow() + timedelta(minutes=30), world.run
    assert run.requester_id is not None
    app = ChannelApp(id=uuid.uuid4(), kind="slack", external_id="T1/A1", org_id=run.org_id, name="Acme", sealed_keys="")
    account = ChannelAccount(id=uuid.uuid4(), channel_app_id=app.id, external_user_id="U1", external_team_id="T1")
    account.external_dm_id, account.user_id = "D1", run.requester_id
    chat = ChannelChat(channel_app_id=app.id, account_id=account.id, thread_id=run.thread_id, external_chat_id="D1")
    chat.external_thread_id, chat.sent_up_to, chat.try_at = "1.0", 2**40, due
    await world.save(app)
    await world.save(account)
    await world.save(chat)
    told: list[str] = []

    async def defer(job: Job, **_: Any) -> None:
        told.append(job.task)

    monkeypatch.setattr(world.env.runs.queue, "defer", defer)
    monkeypatch.setattr(world.env.runs.channels, "in_use", None)  # the listener looked before there was an app
    assert await world.next("catch_up_channels", due - HOUR) == due
    assert await world.next("catch_up_channels", due) is None  # it was looked for, and tried
    await world.do("catch_up_channels", due - MOMENT)
    assert told == []
    await world.do("catch_up_channels", due + MOMENT)
    assert told == ["send_to_channel"]

    # Where the worker sleeps Slack is off: no alarm, and nothing is done.
    sleeps = world.env.settings.model_copy(update={"worker_sleeps": True})
    monkeypatch.setattr(world.env.runs, "settings", sleeps)
    world.env = replace(world.env, settings=sleeps)
    assert await world.next("catch_up_channels", due - HOUR) is None
    await world.do("catch_up_channels", due + MOMENT)
    assert told == ["send_to_channel"]


async def test_an_idle_computer(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    computers = world.env.runs.computers

    async def stopped(*_: Any) -> None: ...

    monkeypatch.setattr(computers, "_stop_at_orgo", stopped)
    used = utcnow()
    computer = BotComputer(org_id=world.run.org_id, bot_id=world.run.bot_id, provider="orgo", name="botdesk-scout")
    computer.remote_id, computer.status, computer.last_used_at = "orgo-1", "running", used
    await world.save(computer)
    due = used + timedelta(minutes=world.env.settings.computer_idle_minutes)
    await world.agrees("stop_idle_computers", due, computer)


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


# A local turn has many clocks, and one that rings needn't change anything. So here a worker that only comes when its
# alarm rings is compared with one that looks all the time: both do the first thing there is to do at the same time.

NOW = utcnow().replace(microsecond=0)
NOT_TAKEN = timedelta(seconds=300)
OFFLINE = timedelta(hours=24)
HAS_CHANGED_THINGS = {"attempts": 1, "steps": MAX_STEPS}  # so no backup model may start it again
A_BACKUP = "a backup model"
A_LOST_CALL = "a call whose maker died"


@pytest.mark.parametrize(
    ("turn", "has", "wait"),
    [
        ({"state": "queued"}, "", NOT_TAKEN),
        ({"state": "queued", "waiting_reason": "offline", "waiting_since": NOW}, "", OFFLINE),
        ({"state": "queued", "waiting_reason": "offline", "waiting_since": NOW}, A_BACKUP, NOT_TAKEN),
        (
            {"state": "queued", "waiting_reason": "offline", "waiting_since": NOW, **HAS_CHANGED_THINGS},
            A_BACKUP,
            OFFLINE,
        ),
        ({"state": "queued", "waiting_reason": "resumed", "resume_at": NOW + HOUR}, A_BACKUP, HOUR + NOT_TAKEN),
        ({"state": "working", "started_at": NOW, "last_event_at": NOW + 3 * HOUR}, "", 62 * MINUTE),
        ({"state": "working", "started_at": NOW}, "", 2 * MINUTE),
        ({"state": "interrupted", "waiting_since": NOW}, "", OFFLINE),
        ({"state": "interrupted", "waiting_since": NOW}, A_BACKUP, NOT_TAKEN),
        ({"state": "interrupted", "waiting_since": NOW, **HAS_CHANGED_THINGS}, A_BACKUP, OFFLINE),
        ({"state": "waiting_limit", "waiting_reason": "limit", "resume_at": NOW + 3 * HOUR}, "", 3 * HOUR),
        ({"state": "waiting_limit", "waiting_reason": "limit", "resume_at": NOW + MINUTE}, A_LOST_CALL, 15 * MINUTE),
        (
            {"state": "waiting_limit", "waiting_reason": "ask", "waiting_since": NOW, "resume_at": NOW + 3 * HOUR},
            "",
            72 * HOUR,
        ),
        ({"state": "parked", "waiting_reason": "call", "waiting_since": NOW}, A_LOST_CALL, 15 * MINUTE),
    ],
)
async def test_a_local_turn(world: World, turn: dict[str, Any], has: str, wait: timedelta) -> None:
    rows: list[Base] = [row := await _turn(world, **turn)]
    if has == A_BACKUP:
        await world.change(Bot, backup_model_id="openai/test")
    elif has == A_LOST_CALL:
        rows.append(await _a_call_that_was_begun(world))
    were = [await world.look(each) for each in rows]

    async def first_move(looks: AsyncIterator[datetime]) -> datetime | None:
        async for moment in looks:
            await world.do("expire_local_turns", moment)
            if await world.look(row) != were[0]:
                return moment
        return None

    with_alarms = await first_move(_when_it_rings(world))
    for each, was in zip(rows, were, strict=True):
        await world.put_back(each, was)
    always_there = await first_move(_all_the_time())

    assert with_alarms == NOW + wait + MOMENT
    assert always_there is not None
    assert always_there >= NOW + wait


async def _when_it_rings(world: World) -> AsyncIterator[datetime]:
    moment: datetime | None = NOW
    while moment is not None and (moment := await world.next("expire_local_turns", moment)) is not None:
        yield moment + MOMENT


async def _all_the_time() -> AsyncIterator[datetime]:
    """Every minute at first, then now and then for four days."""
    for minutes in [*range(1, 20), *range(20, 120, 5), *range(120, 100 * 60, 60)]:
        yield NOW + minutes * MINUTE


async def test_a_local_turn_that_waits_for_a_person_has_no_clock(world: World) -> None:
    await _turn(world, state="parked", waiting_since=NOW)
    assert await world.next("expire_local_turns", NOW) is None


async def _a_call_that_was_begun(world: World) -> ToolExecution:
    call = ToolExecution(
        id=uuid.uuid4(),
        org_id=world.run.org_id,
        run_id=world.run.id,
        tool_call_id=botdesk_call_id("call-1"),
        tool_name="demo.send_email",
        status="started",
        started_at=NOW,
        args_hash="",
    )
    await world.save(call)
    return call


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
