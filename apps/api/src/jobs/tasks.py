"""BotDesk's background jobs (ADR 0013). `JOBS` is the registry every worker runs.

- `run_bot` (deferred): move one run forward (`RunManager.take_turn`).
- `expire_approvals` (every minute): approvals nobody answered in `APPROVAL_EXPIRY_HOURS`
  expire, and their runs carry on told "no" (approvals fail closed, ADR 0004).
- `recover_runs` (every minute): tasks whose child already ended are closed, children still going
  after their task ended are stopped, and parents resume (`RunManager.reconcile_tasks`, one short
  transaction per parent); on Postgres, runs that should be moving but lost their job (a
  crashed worker) get one again.
- `expire_tasks` (every minute): handed-off tasks past their deadline fail as timed out, their
  children are stopped, and parents whose last task that was resume (ADR 0014).
- `expire_local_turns` (every minute): open local turns move on (ADR 0033, 0040): one whose limit has reset
  goes back in the queue; one nobody's desktop took, or whose desktop went quiet, waits for it, or goes
  to the backup model; one that waited or worked too long ends.
- `settle_local_turn` (deferred when something a local turn waits for was decided or done and no agent is
  there to hear it): its approved calls are made, and it goes on (`local_tool_service.settle`).
- `fire_routines` (every minute): each routine that is due starts a run in its creator's DM
  (`routine_service`).
- `fire_follow_ups` (every minute): each follow-up that is due brings its bot back to its chat (ADR 0054,
  `follow_up_service`).
- `poll_triggers` (every minute): each bot trigger that is on ("React to new email") is polled;
  new events post a message in the subscriber's DM and start a tainted run (`trigger_service`).
- `prune_routine_runs` (daily): routine runs older than 90 days, or beyond each routine's
  newest 200, are forgotten.
- `send_away_emails` (every 10 minutes): members who switched the daily email on get their away report
  at their time, when something happened (`away_service`).
- `summarize_thread` (deferred when a run ends and enough messages fell out of what runs read):
  the chat's summary is brought up to date (ADR 0019, `runtime.summarizer`).
- `suggest_lesson` (deferred when a run somebody corrected ends, and after an undo): BotDesk may ask that
  person whether the bot should always work that way (ADR 0062, `runtime.lesson_writer`).
- `drop_old_file_versions` (daily): what bots replaced in files over 30 days ago goes (ADR 0051).
- `prune_messages` (daily): organizations that keep messages for a limited time lose the older
  ones (ADR 0019, `history_service.prune`).
- `tell_people` (deferred when something needs a person, or a job ends): who hears it on their phone;
  `send_push` (deferred for each of their devices) sends it, and tries again when a push service is busy;
  `prune_push_notices` (daily) forgets who was told what a month ago (ADR 0048, `push_notices`).
- `send_to_channel` (deferred when something happened in a chat that began in Slack): brings Slack up to date;
  `read_channel_files` fetches files a member sent there; `refresh_channel_apps` (deferred when an app or its keys
  changed) makes the listener look again; `catch_up_channels` (every ten minutes) finds chats whose wake-up was lost, or
  whose rest after trouble is over, and throws old rows away (ADR 0063, `channels.outbox`, `channels.inbox`).
- `stop_idle_computers` (every minute): bots' cloud computers nobody used for
  COMPUTER_IDLE_MINUTES are stopped, and their running time recorded as usage; removed bots'
  computers Orgo hasn't confirmed deleting yet are deleted again (ADR 0020 §3).

To add a job (routines, Gmail polling…), declare it on `JOBS` in a module this one imports, then
defer it with `queue.defer(Job("name", {...}))`, or give it a `cron` to run on a schedule. See the
backend guide, "Background jobs". One that runs more than once a day also says when it's needed next
(`next_due`), because a server may switch its worker off until then (ADR 0061).
"""

import asyncio
import logging
import math
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from src.channels import outbox
from src.channels.deferred import READ_CHANNEL_FILES, SEND_TO_CHANNEL, send_job
from src.channels.inbox import Inbox
from src.core.database import as_utc, utcnow
from src.emails.templates import approval_reminder_email
from src.jobs.queue import JobEnv, JobRegistry
from src.models import (
    Approval,
    Bot,
    BotComputer,
    FollowUp,
    LocalTurn,
    Membership,
    Organization,
    Routine,
    Run,
    Task,
    TriggerSubscription,
    User,
)
from src.runtime import lesson_writer, summarizer
from src.runtime.chat_model import describe_model_error
from src.runtime.runner import RUN_BOT, SETTLE_LOCAL_TURN, run_job
from src.services import (
    approval_service,
    away_email,
    away_service,
    channel_service,
    email_service,
    follow_up_service,
    history_service,
    local_tool_service,
    local_turn_core,
    local_turn_waits,
    org_plugins,
    push_notices,
    push_service,
    routine_service,
    run_event_service,
    task_service,
    trigger_service,
)
from src.services.away_email import AwayMail
from src.services.email_service import EmailMessage
from src.services.trigger_service import Target

JOBS = JobRegistry()
log = logging.getLogger(__name__)

# `prune_messages` deletes at most this many batches (`history_service.PRUNE_BATCH` rows each) per
# organization a night.
PRUNE_MAX_BATCHES = 200

# A run that can't start yet (its chat's turn, or its bot is busy) tries again this much later.
# A new job, not a retry: it goes to the back of its chat's line, behind the run it waits for.
TURN_RETRY = timedelta(seconds=1)


@JOBS.task(RUN_BOT, retry_after_shutdown=True)
async def run_bot(env: JobEnv, run_id: str, thread_id: str) -> None:
    if not await env.runs.take_turn(uuid.UUID(run_id)):
        job = run_job(uuid.UUID(run_id), uuid.UUID(thread_id))
        await env.queue.defer(replace(job, run_at=utcnow() + TURN_RETRY))


async def _next_expiry(_env: JobEnv, db: AsyncSession, after: datetime) -> datetime | None:
    return await approval_service.next_expiry(db, after)


@JOBS.task("expire_approvals", cron="* * * * *", next_due=_next_expiry, watches=(Approval.expires_at,))
async def expire_approvals(env: JobEnv, timestamp: int) -> None:
    """Each overdue approval in its own short transaction: expired, its `approval_decided` event,
    and the job that resumes its run (the run reads "expired" and carries on told no)."""
    async with env.sessionmaker() as db:
        overdue = await approval_service.overdue(db)
    for approval_id in overdue:
        async with env.sessionmaker() as db:
            thread_id = await _expire(env, db, approval_id)
            await db.commit()
        if thread_id is not None:
            env.runs.bus.announce(thread_id)


async def _expire(env: JobEnv, db: AsyncSession, approval_id: uuid.UUID, *, why: str | None = None) -> uuid.UUID | None:
    """Close an approval nobody answered, say so in its chat and let its run go on. Returns the chat, to announce
    once the caller has committed; None: someone decided it meanwhile."""
    if not await approval_service.expire(db, approval_id, why=why):
        return None
    view = await approval_service.view_by_id(db, approval_id)
    approval = view.approval
    run_event_service.add_event(
        db,
        org_id=approval.org_id,
        thread_id=approval.thread_id,
        run_id=approval.run_id,
        kind="approval_decided",
        data={"approval": approval_service.approval_json(view, env.runs.registry)},
    )
    run = await db.get(Run, approval.run_id)
    if run is not None and run.status == "waiting_approval":
        await env.runs.resume(db, run)
    return approval.thread_id


async def _give_way(env: JobEnv, approval_id: uuid.UUID) -> None:
    """Close a routine's old question now that it ran again. One that fails stays: the next time closes it."""
    try:
        async with env.sessionmaker() as db:
            thread_id = await _expire(env, db, approval_id, why=routine_service.RAN_AGAIN)
            await db.commit()
    except Exception:
        log.exception("Couldn't close the old question %s of a routine.", approval_id)
        return
    if thread_id is not None:
        env.runs.bus.announce(thread_id)


async def _next_reminder(env: JobEnv, db: AsyncSession, after: datetime) -> datetime | None:
    hours = env.settings.approval_reminder_hours
    return await approval_service.next_reminder(db, after, hours=hours) if hours > 0 and env.emails else None


@JOBS.task("remind_approvals", cron="*/5 * * * *", next_due=_next_reminder, watches=(Approval.created_at,))
async def remind_approvals(env: JobEnv, timestamp: int) -> None:
    """Approvals still waiting `APPROVAL_REMINDER_HOURS` after they were asked: one email each, to the
    person the run acts for (else the owners and admins). Each is marked reminded in its own short
    transaction first, so two workers never send the same one; the email goes after the commit."""
    hours = env.settings.approval_reminder_hours
    if hours <= 0 or env.emails is None:
        return
    async with env.sessionmaker() as db:
        due = await approval_service.due_reminders(db, hours=hours)
    for approval_id in due:
        async with env.sessionmaker() as db:
            reminder = await approval_service.take_reminder(db, approval_id)
            await db.commit()
        if reminder is None:
            continue
        url = f"{env.settings.web_app_url.rstrip('/')}/approvals"
        left = max(1, math.ceil((as_utc(reminder.expires_at) - utcnow()).total_seconds() / 3600))
        email = approval_reminder_email(
            bot_name=reminder.bot_name, title=reminder.title, summary=reminder.summary, hours_left=left, url=url
        )
        for address, name in reminder.to:
            message = EmailMessage.build(email, to_email=address, to_name=name, link=url)
            await email_service.send_quietly(env.emails(), message)


TELL_AGAIN_AFTER = (1.0, 5.0)  # seconds


@JOBS.task(push_notices.TELL_PEOPLE, retry_after_shutdown=True)
async def tell_people(env: JobEnv, kind: str, subject_id: str, again: bool = False) -> None:
    """Phone notifications about one thing: who hears it is saved together with the jobs that send it. When the
    database doesn't answer nothing was saved, so it's tried again: nobody else would notice it was missed."""
    for wait in (*TELL_AGAIN_AFTER, None):
        now = utcnow()
        try:
            async with env.sessionmaker() as db:
                told = await push_notices.tell(db, kind, uuid.UUID(subject_id), now=now, again=again)
                for job in told.to_send:
                    await env.queue.defer(job, db=db)
                if told.look_again:
                    await env.queue.defer(push_notices.tell_again(kind, subject_id, now), db=db)
                await db.commit()
            return
        except SQLAlchemyError:
            if wait is None:
                raise
            log.warning("Couldn't save who to tell about %s %s: trying again.", kind, subject_id, exc_info=True)
            await asyncio.sleep(wait)


@JOBS.task(push_notices.SEND_PUSH, retry_after_shutdown=True)
async def send_push(
    env: JobEnv, notice_id: str, device_id: str, user_id: str, attempt: int, joins_line: bool = False
) -> None:
    """One notification to one device. Sent twice after a crash, the second only replaces the first there."""
    now, notice, device, person = utcnow(), uuid.UUID(notice_id), uuid.UUID(device_id), uuid.UUID(user_id)
    if joins_line:  # a later try, due now (`push_notices.send_later`)
        await env.queue.defer(push_notices.send_job(notice, device, person, attempt))
        return
    sender = env.runs.push
    async with env.sessionmaker() as db:
        found = await push_notices.ready(db, notice_id=notice, device_id=device, registry=env.runs.registry, now=now)
        key = await push_service.private_key(db, sender.box) if found else None
    if found is None or key is None:
        return
    delivery = await sender.send(found.device, found.message, key=key, now=now)
    if delivery.state == "gone":
        async with env.sessionmaker() as db:
            await push_service.forget(db, device)
            await db.commit()
    elif delivery.state == "later" and attempt < len(push_notices.RETRY_AFTER):
        run_at = now + max(push_notices.RETRY_AFTER[attempt], delivery.wait)
        again = push_notices.send_job(notice, device, person, attempt + 1)
        await env.queue.defer(push_notices.send_later(again, run_at))


@JOBS.task("prune_push_notices", cron="29 3 * * *")
async def prune_push_notices(env: JobEnv, timestamp: int) -> None:
    async with env.sessionmaker() as db:
        await push_notices.prune(db, datetime.fromtimestamp(timestamp, UTC))
        await db.commit()


async def _next_away_email(env: JobEnv, db: AsyncSession, after: datetime) -> datetime | None:
    return await away_service.next_email(db, after) if env.emails and env.settings.sends_real_email else None


@JOBS.task(
    "send_away_emails",
    cron="*/10 * * * *",
    next_due=_next_away_email,
    watches=(Membership.daily_email_minute, Membership.daily_email_address),
)
async def send_away_emails(env: JobEnv, timestamp: int) -> None:
    """Each member's daily email on its own: one that fails is logged and the others still go. Marked as
    taken care of before it's sent, so two workers never send the same one; a failed one isn't sent again,
    the next day's covers it."""
    if env.emails is None or not env.settings.sends_real_email:
        return
    now = utcnow()
    async with env.sessionmaker() as db:
        due = await away_service.emails_due(db, now)
    for org_id, user_id in due:
        try:
            await _send_away_email(env, org_id, user_id, now)
        except Exception:
            log.exception("Member %s: the daily email couldn't be sent; the next one covers it.", user_id)


async def _send_away_email(env: JobEnv, org_id: uuid.UUID, user_id: uuid.UUID, now: datetime) -> None:
    async with env.sessionmaker() as db:
        member = await away_service.take_email(db, org_id=org_id, user_id=user_id, now=now)
        await db.commit()
        if member is None:
            return  # someone else took it, or it was switched off meanwhile
        message = await _away_message(env, db, member, now)
    if message is not None and env.emails is not None:
        await env.emails().send(message)
    async with env.sessionmaker() as db:
        await away_service.email_covered(db, org_id=org_id, user_id=user_id, until=now)
        await db.commit()


async def _away_message(env: JobEnv, db: AsyncSession, member: Membership, now: datetime) -> EmailMessage | None:
    """Today's email; None when nothing happened."""
    org_id, user_id = member.org_id, member.user_id
    user, org = await db.get_one(User, user_id), await db.get_one(Organization, org_id)
    registry = await org_plugins.org_registry(db, env.runs.registry, org_id, env.runs.mcp)
    since = away_service.email_window(member, now)
    report = await away_service.report(db, org_id=org_id, user_id=user_id, since=since, now=now, registry=registry)
    if not report.anything_new:
        return None
    names = {bot_id: name for bot_id, name in await db.execute(select(Bot.id, Bot.name).where(Bot.org_id == org_id))}
    mail = AwayMail(
        org_id=org_id, org_name=org.name, user_id=user_id, address=user.email, name=user.name, bot_names=names
    )
    return away_email.message(report, mail, env.settings)


async def _nothing_planned(_env: JobEnv, _db: AsyncSession, _after: datetime) -> datetime | None:
    """It puts right what went wrong while a worker was there, and looked since then: the worker sleeps after a quiet
    minute at the earliest."""
    return None


@JOBS.task("recover_runs", cron="* * * * *", next_due=_nothing_planned)
async def recover_runs(env: JobEnv, timestamp: int) -> None:
    await env.runs.reconcile_tasks()
    if env.settings.uses_postgres:  # on SQLite no job is lost while the process runs
        await env.runs.pick_up_stuck_runs()


async def _next_local_turn(env: JobEnv, db: AsyncSession, after: datetime) -> datetime | None:
    return await local_turn_waits.next_due(db, env.settings, after)


@JOBS.task(
    "expire_local_turns",
    cron="* * * * *",
    next_due=_next_local_turn,
    watches=(LocalTurn.state, LocalTurn.waiting_reason, LocalTurn.waiting_since, LocalTurn.resume_at),
)
async def expire_local_turns(env: JobEnv, timestamp: int) -> None:
    """Each local turn that may have to move on in its own short transaction: what changed with its event, and
    the job that resumes its run if it ended. One that fails is logged and left for the next minute."""
    now = datetime.fromtimestamp(timestamp, UTC)
    async with env.sessionmaker() as db:
        due = await local_turn_waits.due(db, env.settings, now)
    for turn_id in due:
        try:
            async with env.sessionmaker() as db:
                moved = await local_turn_waits.move_on(db, turn_id, env.settings, now)
                if moved.resume is not None:
                    await env.runs.resume(db, moved.resume)
                if moved.settle:
                    await env.runs.settle_local_turn(db, turn_id)
                wake = await local_turn_core.who_waits(db, turn_id)
                await db.commit()
            if moved.left is not None:
                await env.runs.stop_as_left(moved.left)
        except Exception:
            log.exception("Couldn't move local turn %s on; the next minute tries again.", turn_id)
            continue
        for key in wake:
            env.runs.bus.announce(key)


@JOBS.task(SETTLE_LOCAL_TURN)
async def settle_local_turn(env: JobEnv, turn_id: str) -> None:
    await local_tool_service.settle(local_tool_service.tool_deps(env.runs), uuid.UUID(turn_id))


async def _next_deadline(_env: JobEnv, db: AsyncSession, after: datetime) -> datetime | None:
    return await task_service.next_deadline(db, after)


@JOBS.task("expire_tasks", cron="* * * * *", next_due=_next_deadline, watches=(Task.deadline_at,))
async def expire_tasks(env: JobEnv, timestamp: int) -> None:
    """Each overdue task in its own short transaction: failed as timed out (card and event), and
    its parent's job when that was its last open task. Then its child is stopped; the child's own
    end finds the task already ended and changes nothing."""
    async with env.sessionmaker() as db:
        overdue = await task_service.overdue(db)
    for task_id in overdue:
        async with env.sessionmaker() as db:
            aftermath = await task_service.expire_overdue(db, task_id)
            task = await db.get(Task, task_id)
            for parent in aftermath.resume:
                await env.runs.resume(db, parent)
            await db.commit()
        if task is not None:
            env.runs.bus.announce(task.thread_id)
        for child_id in aftermath.stop:
            await env.runs.stop(child_id)


async def _next_routine(_env: JobEnv, db: AsyncSession, after: datetime) -> datetime | None:
    return await routine_service.next_start(db, after)


@JOBS.task("fire_routines", cron="* * * * *", next_due=_next_routine, watches=(Routine.next_run_at,))
async def fire_routines(env: JobEnv, timestamp: int) -> None:
    """Each due routine in its own short transaction: its trigger message, its run and the run's
    job together. `timestamp` is the minute this job is for, so a late job fires what was due
    then, and running it twice fires nothing twice (the routine moved on to its next slot). One
    routine that fails is logged and left for the next minute: the others still fire.

    The old questions that give way close after that, each on its own: they can be in another chat (the routine
    had another bot then), and one that can't be closed must not hold up the routine."""
    now = datetime.fromtimestamp(timestamp, UTC)
    async with env.sessionmaker() as db:
        due = await routine_service.due(db, now)
    for routine_id in due:
        try:
            async with env.sessionmaker() as db:
                fired = await routine_service.fire_on_schedule(db, routine_id, now=now, settings=env.settings)
                if fired.run is not None:
                    await env.runs.start(db, [fired.run])
                await db.commit()
        except Exception:
            log.exception("Routine %s failed to fire; the other due routines carry on.", routine_id)
            continue
        if fired.thread_id is not None:
            env.runs.bus.announce(fired.thread_id)
        for approval_id in fired.gives_way:  # so that its unanswered questions don't pile up
            await _give_way(env, approval_id)


async def _next_follow_up(_env: JobEnv, db: AsyncSession, after: datetime) -> datetime | None:
    return await follow_up_service.next_due(db, after)


@JOBS.task("fire_follow_ups", cron="* * * * *", next_due=_next_follow_up, watches=(FollowUp.due_at,))
async def fire_follow_ups(env: JobEnv, timestamp: int) -> None:
    """Each due follow-up in its own short transaction, like the routines: two workers, or a late job run twice,
    start it once (it stops waiting in the transaction that starts its run)."""
    now = datetime.fromtimestamp(timestamp, UTC)
    async with env.sessionmaker() as db:
        due = await follow_up_service.due(db, now)
    for follow_up_id in due:
        try:
            async with env.sessionmaker() as db:
                fired = await follow_up_service.fire_when_due(db, follow_up_id, now=now, settings=env.settings)
                if fired.run is not None:
                    await env.runs.start(db, [fired.run])
                await db.commit()
        except Exception:
            log.exception("Follow-up %s failed to start; the other due ones carry on.", follow_up_id)
            continue
        if fired.thread_id is not None:
            env.runs.bus.announce(fired.thread_id)


async def _next_poll(env: JobEnv, db: AsyncSession, _after: datetime) -> datetime | None:
    """An hour after the worker fell asleep, whoever's mail it is: one wake for all of them."""
    if not await trigger_service.any_on(db):
        return None
    return utcnow() + timedelta(minutes=env.settings.mail_check_minutes_asleep)


@JOBS.task("poll_triggers", cron="* * * * *", next_due=_next_poll, watches=(TriggerSubscription.id,))
async def poll_triggers(env: JobEnv, timestamp: int) -> None:
    """Each subscription on its own: one whose account needs reconnecting, or whose app said no,
    keeps its cursor and says why (`problem`); the others carry on."""
    now = datetime.fromtimestamp(timestamp, UTC)
    async with env.sessionmaker() as db:
        subscriptions = await trigger_service.all_ids(db)
    for subscription_id in subscriptions:
        try:
            await _poll_trigger(env, subscription_id, now)
        except Exception:
            log.exception("Trigger subscription %s failed to poll; the others carry on.", subscription_id)


async def _poll_trigger(env: JobEnv, subscription_id: uuid.UUID, now: datetime) -> None:
    async with env.sessionmaker() as db:
        target = await trigger_service.prepare(db, env.runs.registry, subscription_id)
        await db.commit()
    if not isinstance(target, Target):
        return
    try:
        result = await trigger_service.poll_plugin(env.runs.tool_access, target)
    except Exception as error:  # the plugin's errors are written to be shown (GmailError, HttpError)
        log.warning("Trigger subscription %s: %s", subscription_id, error)
        async with env.sessionmaker() as db:
            await trigger_service.save_problem(db, subscription_id, str(error) or type(error).__name__)
            await db.commit()
        return
    async with env.sessionmaker() as db:
        thread, runs = await trigger_service.record(db, target, result, settings=env.settings, now=now)
        thread_id = thread.id if thread is not None else None
        await env.runs.start(db, runs)
        await db.commit()
    if thread_id is not None:
        env.runs.bus.announce(thread_id)


@JOBS.task("prune_routine_runs", cron="17 3 * * *")
async def prune_routine_runs(env: JobEnv, timestamp: int) -> None:
    """Once a day: keep each routine's history short (`routine_service.prune_runs`)."""
    async with env.sessionmaker() as db:
        await routine_service.prune_runs(db, datetime.fromtimestamp(timestamp, UTC))
        await db.commit()


@JOBS.task(summarizer.SUMMARIZE_THREAD)
async def summarize_thread(env: JobEnv, thread_id: str, bot_id: str) -> None:
    """A model that fails (a revoked key, a timeout) is logged: the next run's end tries again."""
    try:
        await summarizer.summarize(
            env.sessionmaker, env.runs.model_for, env.runs.price_for, uuid.UUID(thread_id), uuid.UUID(bot_id)
        )
    except Exception as error:  # the description never includes a key
        log.warning("Chat %s: the summary wasn't updated. %s", thread_id, describe_model_error(error))


@JOBS.task(lesson_writer.SUGGEST_LESSON)
async def suggest_lesson(env: JobEnv, run_id: str) -> None:
    """Never worth an error anyone sees: without a suggestion the bot works as it did."""
    try:
        await lesson_writer.suggest_lesson(env.runs, uuid.UUID(run_id))
    except Exception as error:  # the description never includes a key
        log.warning("Run %s: no lesson was suggested. %s", run_id, describe_model_error(error))


@JOBS.task("drop_old_file_versions", cron="53 3 * * *")
async def drop_old_file_versions(env: JobEnv, timestamp: int) -> None:
    if dropped := await env.runs.files.drop_old_versions(datetime.fromtimestamp(timestamp, UTC)):
        log.info("Files: %d old versions removed.", dropped)


@JOBS.task("prune_messages", cron="41 3 * * *")
async def prune_messages(env: JobEnv, timestamp: int) -> None:
    """Once a day: each organization with a limit loses its older messages, in its own transaction."""
    now = datetime.fromtimestamp(timestamp, UTC)
    async with env.sessionmaker() as db:
        limits = await history_service.retention_limits(db)
    for org_id, days in limits:
        try:
            for _ in range(PRUNE_MAX_BATCHES):  # short transactions; what's left waits for tomorrow
                async with env.sessionmaker() as db:
                    deleted = await history_service.prune(db, org_id, now - timedelta(days=days))
                    await db.commit()
                if not deleted:
                    break
        except Exception:
            log.exception("Organization %s: old messages weren't deleted; the others carry on.", org_id)


async def _next_idle_stop(env: JobEnv, db: AsyncSession, after: datetime) -> datetime | None:
    return await env.runs.computers.next_idle_stop(db, after)


@JOBS.task("stop_idle_computers", cron="* * * * *", next_due=_next_idle_stop, watches=(BotComputer.status,))
async def stop_idle_computers(env: JobEnv, timestamp: int) -> None:
    """Each idle computer on its own: one Orgo refuses to stop (or to delete) is tried again next minute."""
    stopped = await env.runs.computers.stop_idle(datetime.fromtimestamp(timestamp, UTC))
    deleted = await env.runs.computers.retry_deletions()
    if stopped or deleted:
        log.info("Cloud computers: %d idle one(s) stopped, %d removed bot(s)' deleted.", stopped, deleted)


@JOBS.task(SEND_TO_CHANNEL, retry_after_shutdown=True)
async def send_to_channel(
    env: JobEnv, chat_id: str, conversation: str, again: str | None = None, joins_line: bool = False
) -> None:
    """Bring Slack up to date with one chat (ADR 0063). One that waited for its time only joins the line now."""
    if joins_line:
        await env.queue.defer(send_job(uuid.UUID(chat_id), conversation))
        return
    pace = env.runs.channels.pace
    await outbox.Outbox(env.runs, pace=pace).bring_up_to_date(
        uuid.UUID(chat_id), again=uuid.UUID(again) if again else None
    )


@JOBS.task(READ_CHANNEL_FILES, retry_after_shutdown=True)
async def read_channel_files(env: JobEnv, update_id: str, attempt: int = 0) -> None:
    """Fetch the files that came with a message in Slack, then post all of it (ADR 0063)."""
    await Inbox(env.runs).read_files(uuid.UUID(update_id), attempt)


@JOBS.task(channel_service.REFRESH_CHANNEL_APPS)
async def refresh_channel_apps(env: JobEnv) -> None:
    """An organization's Slack app came, went or has other keys: this worker's listener looks again. Another
    worker's notices with its next message."""
    env.runs.channels.changed.set()


async def _next_in_slack(env: JobEnv, db: AsyncSession, after: datetime) -> datetime | None:
    """Slack needs a worker that's always on (ADR 0063). Where it sleeps `catch_up` does nothing, so an alarm for a chat
    left over from before would ring again and again. That's also why no column is watched."""
    return None if env.settings.worker_sleeps else await outbox.next_due(db, after)


@JOBS.task("catch_up_channels", cron="*/10 * * * *", next_due=_next_in_slack)
async def catch_up_channels(env: JobEnv, timestamp: int) -> None:
    """What a lost wake-up or a long rest after trouble left behind (`outbox.due`). Nothing where nobody uses Slack."""
    await outbox.catch_up(env.runs, datetime.fromtimestamp(timestamp, UTC))
