"""Moves runs forward, as jobs on the job queue (ADR 0013).

Posting a message saves queued runs and, in the same transaction, a `run_bot` job for each
(`RunManager.start`). A worker takes the job and calls `RunManager.take_turn`, which starts the
run when it's its chat's turn (one run at a time per chat), runs the graph, and ends it as
succeeded, failed or cancelled, or pauses it:

- **waiting_approval:** the graph called `interrupt()`. The job ends; the run is rows in
  Postgres. When a person decides (or the approval expires), `RunManager.resume` defers another
  `run_bot` job, which continues the same checkpoint with `Command(resume=...)`.
- **waiting_handoff:** the run handed tasks to teammate bots (ADR 0014) and paused in
  `wait_for_tasks`. Its job ends, so the chat's lock is free for the children. When the last of
  its tasks ends, `task_service` says so and `resume` defers its job, which continues the
  checkpoint with the tasks' results (`task_service.resume_answer`).
- **waiting_desktop:** the run's model step is a local turn on its requester's computer (ADR 0033),
  paused in `desktop_turn`. When the turn ends (the desktop finishes it, it expires, the desktop is lost
  or unlinked), whoever ended it resumes the run, which reads how the turn ended
  (`local_turn_service.resume_answer`).
- **needs_attention:** a tool may have half run. A person has to look. When they answer (It was
  done / It wasn't done, `run_service.resolve_attention`), `resume` defers its job, which carries
  on from the checkpoint: the call's node runs again and reads the answer instead of the tool.

When a run ends, `task_service.run_ended` ends its task if it was a child (resuming the parent
when it was the last one), and cancels the tasks it still had open (their children are stopped).

A run the worker was in the middle of when it stopped (a restart, a crash) is still `running`;
its job comes back and `take_turn` carries on from the last saved step (Postgres checkpoints).
On SQLite, checkpoints live in memory, so such runs fail instead (`recover_after_restart`).
"""

import asyncio
import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import Any, cast

from langchain_core.language_models import BaseChatModel
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.errors import GraphRecursionError
from langgraph.types import Command
from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import AsyncConnectionPool
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.browser.browsers import Browsers, local_browser_settings
from src.channels.hub import ChannelHub
from src.core.config import Settings
from src.core.database import POOL_MAX_LIFETIME_SECONDS, IdleCheck, postgres_connect_args, utcnow
from src.core.secrets import SecretBox
from src.core.tasks import until_empty
from src.jobs.queue import Job, JobQueue, run_key, run_lock
from src.mcp.client import McpNetwork
from src.models import Run
from src.plugins.registry import ToolRegistry, build_registry
from src.runtime.chat_model import ModelPrice, ModelResolver
from src.runtime.checking.connected import CheckersFor, ConnectedCheckers
from src.runtime.checking.second_opinion import second_opinion
from src.runtime.event_bus import EventBus
from src.runtime.graph import RunDeps, RunError, RunState, RunStopped, build_graph
from src.runtime.graph.check_step import CHECK_NODE, answer_to_keep
from src.runtime.graph.context import _taught as taught_in
from src.runtime.graph.context import models_to_start_with
from src.runtime.graph.errors import NoModel
from src.runtime.graph.rounds import NEXT_ROUND, may_go_on
from src.runtime.lesson_writer import suggest_job
from src.runtime.limits import ROUNDS, RunLimits, time_limit_message
from src.runtime.memory import MemoryService, NoMemory
from src.runtime.reporter import RunReporter
from src.runtime.summarizer import summarize_job
from src.runtime.tool_access import ToolAccessProvider
from src.runtime.tool_pipeline import NeedsAttention
from src.services import (
    approval_service,
    follow_up_service,
    history_service,
    lesson_signals,
    local_turn_core,
    local_turn_service,
    local_turn_waits,
    offer_service,
    offer_signals,
    push_notices,
    push_service,
    round_service,
    run_event_service,
    run_service,
    task_service,
    tool_execution_service,
)
from src.services.browser_tools import BrowserTools
from src.services.code_work import CodeWork
from src.services.computer_service import Computers
from src.services.computer_tools import ComputerTools
from src.services.credential_vault import CredentialVault
from src.services.desktop_service import BotInChat
from src.services.file_tools import FileTools
from src.services.follow_up_tools import FollowUpTools
from src.services.mcp_server_service import McpRuntime
from src.services.model_catalog import ModelCatalog
from src.services.oauth_flow import OAuth
from src.services.picture_service import Pictures
from src.services.push_notices import NoticeKind
from src.services.push_sender import PushSender
from src.services.tracing_service import Tracers
from src.services.web_tools import WebTools
from src.services.workshop_tools import WorkshopTools

logger = logging.getLogger(__name__)

RUN_BOT = "run_bot"  # the job that moves one run forward (src/jobs/tasks.py)
SETTLE_LOCAL_TURN = "settle_local_turn"  # the job that moves on a local turn without an agent (ADR 0040)
RECONCILE_BATCH = 100  # parents `reconcile_tasks` looks at per pass
PAUSED_FOR_A_ROUND = "next_round"  # an outcome that is never saved: the runner goes straight on
KEEP_ANSWER_SECONDS = 20.0  # to save an answer that was already written when its run ended
SOMETHING_WENT_WRONG = "Something went wrong while replying. Try again."


@dataclass(frozen=True)
class RunTicket:
    """The few facts about a run needed to start it (copied, so no database object is shared)."""

    id: uuid.UUID
    org_id: uuid.UUID
    thread_id: uuid.UUID
    bot_id: uuid.UUID
    max_steps: int
    max_seconds: int
    # The member the run acts for (its requester): their own model key comes before the
    # organization's, and serves nobody else's runs. None: no member's key at all.
    requester_id: uuid.UUID | None = None
    has_read: bool = False  # `Run.has_read`

    @classmethod
    def of(cls, run: Run) -> "RunTicket":
        return cls(
            run.id,
            run.org_id,
            run.thread_id,
            run.bot_id,
            run.max_steps,
            run.max_seconds,
            run.requester_id,
            run.has_read,
        )


@dataclass(frozen=True)
class Outcome:
    """How one stretch of a run ended."""

    # succeeded | failed | cancelled | waiting_approval | waiting_handoff | waiting_desktop | needs_attention
    status: str
    error: str | None = None
    code: str | None = None  # why it failed, for the web: "budget" when out of budget
    approval_id: str | None = None  # when waiting_approval: the approval it waits for
    task_ids: tuple[str, ...] = ()  # when waiting_handoff: the tasks it waits for
    local_turn_id: str | None = None  # when waiting_desktop: the local turn it waits for
    next_round: int | None = None  # it isn't over: at its limit, it goes on by itself with this round
    worked: float = 0.0  # how many seconds the stretch took
    asked_in_own_chat: bool = False  # it did what a person's own message asked for, in their own chat with the bot


class RunManager:
    def __init__(
        self,
        *,
        settings: Settings,
        sessionmaker: async_sessionmaker[AsyncSession],
        checkpointer: BaseCheckpointSaver[Any],
        memory: MemoryService | None = None,
        bus: EventBus | None = None,
        registry: ToolRegistry | None = None,
        secrets: SecretBox,
        queue: JobQueue,
        catalog: ModelCatalog | None = None,
    ) -> None:
        self.settings = settings
        self.queue = queue
        self.sessionmaker = sessionmaker
        self.bus = bus or EventBus()
        self.memory: MemoryService = memory or NoMemory()
        vault = CredentialVault.from_settings(settings)
        # The Files tools keep files through the same service as people's uploads (ADR 0017).
        self.files = FileTools(sessionmaker, settings, vault)
        # Bots' browsers (Local or a cloud provider's) start on first use, on a thread of their own (ADR 0017).
        self.browsers: Browsers | None = Browsers(local_browser_settings(settings))
        browser_access = BrowserTools(self.browsers, sessionmaker, settings, vault)
        # Bots' cloud computers at the organization's provider (ADR 0020). main.py points its
        # `transport` at the app's outbound network (tests: a fake Orgo).
        self.computers = Computers(sessionmaker, settings, vault)
        # Bots on the web (ADR 0038). main.py points its `transport` at the app's outbound network (tests).
        self.pictures = Pictures(sessionmaker, settings, vault)
        self.web = WebTools(sessionmaker, settings, vault, secrets, lambda: self.tool_access)
        # Tasks worked out with code at an AI company (ADR 0053). main.py points its `transport` like the others'.
        self.code = CodeWork(sessionmaker, settings, secrets, self.files)
        # Notifications on people's phones (ADR 0048). main.py points its `transport` at the app's outbound
        # network (tests); without it, through the guard against private addresses.
        self.push = PushSender(settings)
        # Slack (ADR 0063). main.py points its `slack.transport` at the app's outbound network (tests).
        self.channels = ChannelHub(settings)
        # Bots that come back by themselves (ADR 0054).
        self.follow_ups = FollowUpTools(sessionmaker, lambda: self.registry, self.bus)
        # Each organization's LangSmith tracing, when it set it up (ADR 0023).
        self.tracing = Tracers(sessionmaker, vault)
        computer_access = ComputerTools(self.computers, sessionmaker, settings, vault)
        # The Manager's BotDesk tools act through the web's own controllers (ADR 0029): that layer imports
        # this module, so it's imported here, once the runner exists.
        from src.api.platform_tools import PlatformTools

        self.registry = registry or build_registry(
            settings.plugin_ids,
            files_access=self.files,
            browser_access=browser_access,
            computer_access=computer_access,
            platform_access=PlatformTools(sessionmaker, lambda: self, vault),
            web_access=self.web,
            follow_up_access=self.follow_ups,
            workshop_access=WorkshopTools(self.files, self.code),
        )
        # What tools may reach: their plugin's hosts, with its connection's credential (ADR 0010).
        # Tests set `tool_access.transport` to answer tools' requests without a network.
        # OAuth tokens are refreshed just before a tool uses them (services/oauth_flow.py).
        oauth = OAuth(settings, vault, self.registry)
        # In tests, GMAIL_API_BASE_URL points tool calls at a fake Gmail (ignored unless ENVIRONMENT=test).
        self.tool_access = ToolAccessProvider(
            sessionmaker, self.registry, vault, oauth=oauth, rebase=oauth.test_hosts()
        )
        # The organization's MCP servers (ADR 0012): their header keys and where we may connect.
        # Tests swap in a network that reaches a local test server.
        # OAuth servers (slice 7.3) sign in through the same OAuth service and refresh lease.
        self.mcp = McpRuntime(
            vault, McpNetwork(allow_private=settings.allow_private_mcp_urls), oauth=oauth, sessionmaker=sessionmaker
        )
        resolver = ModelResolver(settings, sessionmaker, secrets, catalog)
        # (org id, model id, requester id) → the chat model, with the requester's own key or the
        # org's. Tests swap in a fake model here.
        self.model_for: Callable[[uuid.UUID, str, uuid.UUID | None], Awaitable[BaseChatModel]] = resolver
        # (org id, model id, requester id) → its price, for budgets and usage records. Tests swap
        # in prices here.
        self.price_for: Callable[[uuid.UUID, str, uuid.UUID | None], Awaitable[ModelPrice]] = resolver.price
        # (org id, requester id, on their computer) → the default model's id for them, or None.
        self.default_model = resolver.default
        # (org id, the model that did the work, requester id) → who may check that work (ADR 0041).
        # Tests swap in their own.
        self.connected_checkers = ConnectedCheckers(settings, sessionmaker, secrets, catalog)
        self.checkers_for: CheckersFor = self.connected_checkers
        # Tests about chats (not replies) switch this off: runs are created but never start.
        self.enabled = True
        self._graph = build_graph(checkpointer)
        # The runs executing in this process (their jobs' tasks), so Stop can cancel one at once.
        self._runs: dict[uuid.UUID, asyncio.Task[Any]] = {}
        # Keep a reference to every task: asyncio only holds weak ones, and a task that is
        # garbage-collected mid-run just vanishes.
        self._background: set[asyncio.Task[None]] = set()
        # Writes that must land even when their run is stopped or the API shuts down (usage).
        self._unstoppable: set[asyncio.Task[None]] = set()

    async def start(self, db: AsyncSession, runs: list[Run]) -> None:
        """Defer a job for each new run, in `db`'s transaction: the runs and their jobs are saved
        together when the caller commits. New runs take their bot's own limits per task first."""
        await run_service.apply_bot_limits(db, runs)
        if not self.enabled:
            return
        for run in runs:
            await self.queue.defer(run_job(run.id, run.thread_id), db=db)

    async def resume(self, db: AsyncSession, run: Run) -> None:
        """Defer the job that continues a paused run, in `db`'s transaction: with the decision, for
        an approval (the job reads the answer from the approval), or with the end of its last open
        task, for a handoff (the job reads the tasks' results)."""
        await self.start(db, [run])

    async def settle_local_turn(self, db: AsyncSession, turn_id: uuid.UUID) -> None:
        """Defer the job that moves on a local turn whose agent isn't there to do it (ADR 0040), in `db`'s
        transaction: something it waits for was decided or done."""
        if self.enabled:
            await self.queue.defer(settle_turn_job(turn_id), db=db)

    async def _settle_parked_parent(self, db: AsyncSession, child_run_id: uuid.UUID) -> None:
        """This run ended: a parked turn whose agent handed it over may go on."""
        if (turn_id := await local_turn_waits.parked_turn_of_task(db, child_run_id)) is not None:
            await self.settle_local_turn(db, turn_id)

    async def tell(self, db: AsyncSession, kind: NoticeKind, subject_id: uuid.UUID, org_id: uuid.UUID) -> None:
        """Say on people's phones that this waits for them, or ended (`push_notices` decides who hears it):
        its job, in `db`'s transaction. None in an organization where nobody switched that on."""
        if await push_service.anyone_has_one(db, org_id):
            await self.queue.defer(push_notices.tell_job(kind, subject_id), db=db)

    async def _tell_it_is_stuck(self, db: AsyncSession, run_id: uuid.UUID, org_id: uuid.UUID) -> None:
        if call := await tool_execution_service.started_call(db, run_id):
            await self.tell(db, "attention", call.id, org_id)

    async def _start_queued_behind(self, db: AsyncSession, run: Run) -> None:
        """Messages written to the bot while its local turn was open take their turn now, after this one: one run
        answers all a person wrote, and the others end as read. The caller commits."""
        queued = await run_service.queued_behind(db, run)
        read = await run_service.read_together(db, queued)
        for ended, reader, message_id in read:
            where = {"org_id": ended.org_id, "thread_id": ended.thread_id}
            done = {"status": "cancelled"}
            run_event_service.add_event(db, **where, run_id=ended.id, kind="run_finished", data=done)
            data = {"messageId": str(message_id)}
            run_event_service.add_event(db, **where, run_id=reader.id, kind="message_read", data=data)
        ended_ids = {ended.id for ended, _, _ in read}
        await self.start(db, [run for run in queued if run.id not in ended_ids])

    async def requester_left(
        self, *, org_id: uuid.UUID, user_id: uuid.UUID, thread_id: uuid.UUID | None = None
    ) -> None:
        """Someone isn't in this chat any more (None: in the organization), and that's saved: what works there on
        their computer, on their plan, stops, and what waits for an approval only they could have given. No bot
        comes back for them (ADR 0054). The rest goes on: it's the chat's, and the people in it can stop it."""
        await self.cancel_follow_ups(
            org_id=org_id, requester_id=user_id, thread_id=thread_id, reason=follow_up_service.PERSON_LEFT
        )
        async with self.sessionmaker() as db:
            going = await local_turn_core.open_turns_of(db, org_id=org_id, user_id=user_id, thread_id=thread_id)
            going += await approval_service.runs_nobody_can_decide(
                db, org_id=org_id, user_id=user_id, thread_id=thread_id
            )
        for run_id in dict.fromkeys(going):
            await self.stop_as_left(run_id)

    async def cancel_follow_ups(
        self,
        *,
        org_id: uuid.UUID,
        reason: str,
        bot_id: uuid.UUID | None = None,
        requester_id: uuid.UUID | None = None,
        thread_id: uuid.UUID | None = None,
    ) -> None:
        """Nothing brings this bot back (there), or any bot for this person, and the cards say why. Once the change
        that ends them is saved."""
        async with self.sessionmaker() as db:
            chats = await follow_up_service.cancel_all(
                db, org_id=org_id, reason=reason, bot_id=bot_id, requester_id=requester_id, thread_id=thread_id
            )
            await db.commit()
        for chat in chats:
            self.bus.announce(chat)

    async def stop_as_left(self, run_id: uuid.UUID) -> None:
        """Whoever asked for this run isn't in its chat any more: it stops, and the chat says why."""
        await self.stop(run_id, why=local_turn_core.REQUESTER_LEFT)

    async def stop(self, run_id: uuid.UUID, *, why: str | None = None) -> None:
        """Stop button (and the cascade, and the task timeout). A queued or paused run is cancelled
        on the spot: its pending approvals expire, and its open tasks are cancelled (their children
        stop too). A running one gets the Stop flag and is aborted now. If it was a task's child,
        its task fails as stopped and the parent may resume. Stopping an ended run does nothing.
        `why`: nobody pressed Stop, so a run that ends here fails with this reason, for the chat to show."""
        aftermath = task_service.Aftermath()
        async with self.sessionmaker() as db:
            run = await db.get(Run, run_id)
            if run is None:
                return
            ticket = RunTicket.of(run)
            waited_for_desktop = run.status == "waiting_desktop"
            stop = await run_service.request_stop(db, run, why=why)
            ended_here = stop == "ended"
            if ended_here:  # it wasn't running
                for approval_id in await approval_service.expire_for_run(db, run.id):
                    view = await approval_service.view_by_id(db, approval_id)
                    run_event_service.add_event(
                        db,
                        org_id=run.org_id,
                        thread_id=run.thread_id,
                        run_id=run.id,
                        kind="approval_decided",
                        data={"approval": approval_service.approval_json(view, self.registry)},
                    )
                status = "failed" if why else "cancelled"
                run_event_service.add_event(
                    db,
                    org_id=run.org_id,
                    thread_id=run.thread_id,
                    run_id=run.id,
                    kind="run_failed" if why else "run_finished",
                    data={"status": status, "error": why} if why else {"status": status},
                )
                aftermath = await task_service.run_ended(db, run.id, status=status, error=why, code=None)
                for parent in aftermath.resume:
                    await self.resume(db, parent)
                await local_turn_service.run_ended(db, run.id)  # its desktop app is told to stop
                await follow_up_service.show_unanswered(db, run.id)
                await self._settle_parked_parent(db, run.id)
                if waited_for_desktop:
                    await self._start_queued_behind(db, run)
            await db.commit()
            thread_id = run.thread_id
        self.bus.announce(thread_id)
        if stop != "nothing":  # a second press would cut off the saving of the answer it already had
            await self.stop_now(run_id)  # if it's running, stop it now, not at its next step
        if ended_here:  # its answer may be written already, and its check cut off by a restart
            await self._keep_answer(ticket, self._deps(ticket, self._reporter(ticket)), Outcome("cancelled"))
            await self.learn_from(run_id)
        for child_id in aftermath.stop:
            await self.stop(child_id)

    async def reconcile_tasks(self) -> None:
        """The handoffs' safety net (recovery, every minute): tasks whose child already ended are
        ended, the open tasks of runs that already ended are cancelled, children still going after
        their task ended are stopped, and parents whose tasks have all ended resume. One short
        transaction per parent, in a stable order and at most `RECONCILE_BATCH` per pass, so passes
        on several workers (and `expire_tasks`) never hold many locks at once."""
        async with self.sessionmaker() as db:
            parents = await task_service.to_reconcile(db, limit=RECONCILE_BATCH)
        for parent_id in parents:
            try:
                async with self.sessionmaker() as db:
                    aftermath = await task_service.reconcile(db, parent_id)
                    for parent in aftermath.resume:
                        await self.resume(db, parent)
                    parent_run = await db.get(Run, parent_id)  # already loaded by `reconcile`
                    await db.commit()
                if parent_run is not None:
                    self.bus.announce(parent_run.thread_id)
                for child_id in aftermath.stop:
                    await self.stop(child_id)
            except Exception:
                logger.exception("Couldn't reconcile the tasks of run %s; the next pass tries again.", parent_id)

    async def stop_now(self, run_id: uuid.UUID) -> None:
        """Stop a running run straight away, not at its next step (its Stop flag is already
        saved): cancel it here, or ask the worker running it to."""
        if task := self._runs.get(run_id):
            task.cancel()
        else:
            await self.queue.abort(run_key(run_id))

    def in_background(self, work: Coroutine[Any, Any, None]) -> None:
        """Fire-and-forget work (like saving memories) that must not fail or slow a run."""
        task = asyncio.create_task(self._log_failure(work))
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    async def unstoppable(self, work: Coroutine[Any, Any, None]) -> None:
        """Run `work` to the end even if the caller is cancelled (Stop, shutdown): it runs as its
        own task, which `close` waits for instead of cancelling. Keep such work short."""
        task = asyncio.create_task(self._log_failure(work))
        self._unstoppable.add(task)
        task.add_done_callback(self._unstoppable.discard)
        await asyncio.shield(task)

    async def warm_price(self, org_id: uuid.UUID, model_id: str) -> None:
        """Look up a model's price now (a bot was saved with it), so its first run doesn't wait for
        OpenRouter's model list. Never fails."""
        try:
            await self.price_for(org_id, model_id, None)
        except Exception:
            logger.warning("Couldn't look up the price of %s", model_id)

    async def wait_until_idle(self) -> None:
        """Wait until no run job is waiting or running and every background task has finished
        (tests use this). A run that pauses for approval counts as finished: its job has ended."""
        await self.queue.wait_until_idle()
        while self._background or self._unstoppable:
            await until_empty(self._background)
            await until_empty(self._unstoppable)
            await self.queue.wait_until_idle()  # a background task may have started a run

    async def recover_after_restart(self) -> None:
        """When a worker starts (and once a minute): runs that should be moving but have no job
        get one again. That's a run left `running` by a crash (it carries on from its last saved
        step), a `queued` one, and one `waiting_approval` whose approval was already decided.

        On SQLite nothing survives a restart (jobs and checkpoints live in memory), so unfinished
        runs fail with a clear message instead, or wait for a person if a tool call was half done.
        Runs waiting for approval stay paused either way."""
        if self.settings.uses_postgres:
            await self.reconcile_tasks()
            await self.pick_up_stuck_runs()
            return
        async with self.sessionmaker() as db:
            for run in await run_service.fail_interrupted_runs(db):
                reporter = self._reporter(RunTicket.of(run))
                if run.status == "needs_attention":
                    reporter.add(db, "run_needs_attention", {"status": run.status, "error": run.error})
                    await self._tell_it_is_stuck(db, run.id, run.org_id)
                else:
                    reporter.add(db, "run_failed", {"status": "failed", "error": run_service.RESTART_ERROR})
                    await self.tell(db, "failed", run.id, run.org_id)
            await db.commit()
        # Children that just failed end their tasks, and parents waiting for them resume (and
        # fail: their checkpoints were in memory too).
        await self.reconcile_tasks()

    async def pick_up_stuck_runs(self) -> None:
        """Postgres only: give every run that should be moving but has no job a job again."""
        async with self.sessionmaker() as db:
            stuck = await run_service.runs_to_pick_up(db)
        await self.queue.recover([run_job(run_id, thread_id) for run_id, thread_id in stuck])

    @property
    def has_background_work(self) -> bool:
        """Work no job stands for is going on, like saving what a bot remembers: too early to end this process."""
        return bool(self._background or self._unstoppable or self.computers.has_background_work)

    async def close(self) -> None:
        """At shutdown (after the worker stopped): stop background work, and let the usage writes
        of stopped runs finish."""
        for task in self._background:
            task.cancel()
        await asyncio.gather(*self._background, return_exceptions=True)
        await asyncio.gather(*self._unstoppable, return_exceptions=True)
        if self.browsers is not None:
            await self.browsers.close()
        await self.channels.close()
        self.tracing.flush()

    # The life of one run

    async def take_turn(self, run_id: uuid.UUID) -> bool:
        """The `run_bot` job: move this run forward. Starts a queued run, resumes a paused one
        whose approval was decided (or whose half-run call a person answered for), or carries on
        with one a restart interrupted. Does nothing for a run that has ended or still waits for
        a person; safe to call again.

        False when the run can't go yet (an older run in its chat is still queued, or its bot
        already has `BOT_MAX_RUNNING_RUNS` going): defer the job again a little later. A run whose bot
        waits for a local agent in the same chat is left alone: that run starts it (`_start_queued_behind`)."""
        async with self.sessionmaker() as db:
            run = await db.get(Run, run_id)
            if run is None:
                return True
            ticket, status = RunTicket.of(run), run.status
            # Continue or Try again (a run that failed, queued again): it has used steps already.
            continuing = status == "queued" and run.steps_used > 0
            left = status == "queued" and await run_service.left_its_group(db, run)
            behind = status == "queued" and await run_service.waits_behind_a_local_turn(db, run.id)
        if left:  # its bot was taken out of the group after this run was queued: it never starts
            await self.stop(run_id)
            return True
        if behind:
            return True
        reporter = self._reporter(ticket)
        graph_input: Any
        if status == "queued":
            claimed = await self._claim(ticket, "queued")
            if claimed is not True:
                return claimed is None
            async with self.sessionmaker() as db:
                await task_service.child_started(db, ticket.id)  # a task's child: its task is working
                await db.commit()
            if continuing:
                # On from where it stopped, every step it took still in its checkpoint (from the start
                # if the checkpoint is gone: in-memory checkpoints don't survive a restart).
                snapshot = await self._graph.aget_state(self._config(ticket))
                await reporter.send("run_resumed", {"botId": str(ticket.bot_id), "after": "limit"})
                if any("limit" in paused.value for paused in snapshot.interrupts):
                    graph_input = Command(resume=True)  # it answered at its limit and waits in `stopped_at_limit`
                else:
                    graph_input = None if snapshot.next else {}
            else:
                await reporter.send("run_started", _started(ticket))
                graph_input = {}
        elif status == "waiting_approval":
            snapshot = await self._graph.aget_state(self._config(ticket))
            answer = None
            if snapshot.interrupts:
                answer = await self._answer(uuid.UUID(snapshot.interrupts[0].value["approvalId"]))
                if answer is None:
                    return True  # nobody has decided yet
            claimed = await self._claim(ticket, "waiting_approval")
            if claimed is not True:
                return claimed is None
            if answer is None:
                # The checkpoint is gone (in-memory checkpoints don't survive a restart).
                await self._finish(ticket, reporter, Outcome("failed", run_service.LOST_PAUSE_ERROR))
                return True
            await reporter.send("run_resumed", {"botId": str(ticket.bot_id), "after": "approval"})
            graph_input = Command(resume=answer)
        elif status == "waiting_handoff":
            snapshot = await self._graph.aget_state(self._config(ticket))
            task_ids = snapshot.interrupts[0].value.get("taskIds") if snapshot.interrupts else None
            async with self.sessionmaker() as db:
                tasks_answer = await task_service.resume_answer(db, ticket.id, task_ids)
            if tasks_answer is None:
                return True  # a task is still open; the last one to end defers this job again
            claimed = await self._claim(ticket, "waiting_handoff")
            if claimed is not True:
                return claimed is None
            if not snapshot.interrupts:
                # The checkpoint is gone (in-memory checkpoints don't survive a restart).
                await self._finish(ticket, reporter, Outcome("failed", run_service.LOST_PAUSE_ERROR))
                return True
            await reporter.send("run_resumed", {"botId": str(ticket.bot_id), "after": "tasks"})
            graph_input = Command(resume=tasks_answer)
        elif status == "waiting_desktop":
            async with self.sessionmaker() as db:
                turn_answer = await local_turn_service.resume_answer(db, ticket.id)
            if turn_answer is None:
                return True  # its turn is still queued or working; whatever ends it defers this job again
            snapshot = await self._graph.aget_state(self._config(ticket))
            claimed = await self._claim(ticket, "waiting_desktop")
            if claimed is not True:
                return claimed is None
            async with self.sessionmaker() as db:
                await self._start_queued_behind(db, run)
                await db.commit()
            if not snapshot.interrupts:
                # The checkpoint is gone (in-memory checkpoints don't survive a restart).
                await self._finish(ticket, reporter, Outcome("failed", run_service.LOST_PAUSE_ERROR))
                return True
            await reporter.send("run_resumed", {"botId": str(ticket.bot_id), "after": "desktop"})
            graph_input = Command(resume=turn_answer)
        elif status == "needs_attention":
            async with self.sessionmaker() as db:
                if await tool_execution_service.runs_with_a_started_call(db, [ticket.id]):
                    return True  # nobody has said yet whether the call was done
            snapshot = await self._graph.aget_state(self._config(ticket))
            claimed = await self._claim(ticket, "needs_attention")
            if claimed is not True:
                return claimed is None
            if not snapshot.next:
                # The checkpoint is gone (in-memory checkpoints don't survive a restart).
                await self._finish(ticket, reporter, Outcome("failed", run_service.LOST_PAUSE_ERROR))
                return True
            await reporter.send("run_resumed", {"botId": str(ticket.bot_id), "after": "attention"})
            graph_input = None  # on from the last saved step: the call that stopped it, now answered
        elif status == "running":
            # A restart stopped it mid-way: carry on from the last saved step (from the start if
            # it hadn't saved one). A tool call left half done stops it as needs_attention.
            snapshot = await self._graph.aget_state(self._config(ticket))
            await reporter.send("run_resumed", {"botId": str(ticket.bot_id)})
            graph_input = None if snapshot.values else {}
        else:
            return True
        self._runs[ticket.id] = task = asyncio.current_task()  # type: ignore[assignment]
        try:
            outcome = await self._execute(ticket, reporter, graph_input)
        finally:
            if self._runs.get(ticket.id) is task:
                del self._runs[ticket.id]
        await self._finish(ticket, reporter, outcome)
        return True

    async def has_saved_step(self, run_id: uuid.UUID) -> bool:
        """Whether a run that ended can go on from where it was. On Postgres its checkpoint is always there (this
        process may not be the one that reads it). In memory (SQLite) checkpoints don't survive a restart, and
        the run would start from nothing."""
        if self.settings.uses_postgres:
            return True
        snapshot = await self._graph.aget_state({"configurable": {"thread_id": str(run_id)}})
        return bool(snapshot.next or snapshot.interrupts)

    async def _claim(self, ticket: RunTicket, from_status: str) -> bool | None:
        """True if this run is now running; False if it must wait its turn; None if it ended (or
        was stopped) meanwhile. The guarded UPDATE in `claim_run` keeps one running run per chat
        across workers, under the job queue's lock per chat."""
        async with self.sessionmaker() as db:
            if await run_service.claim_run(
                db, ticket.id, bot_cap=self.settings.bot_max_running_runs, from_status=from_status
            ):
                return True
            return False if await run_service.run_status(db, ticket.id) == from_status else None

    async def _answer(self, approval_id: uuid.UUID) -> dict[str, Any] | None:
        async with self.sessionmaker() as db:
            return await approval_service.answer_to(db, approval_id)

    @staticmethod
    def _config(ticket: RunTicket) -> RunnableConfig:
        # Checkpoints are saved under the run id. Our step limit (checked in call_model) is the
        # real guard; LangGraph's recursion limit only stops a graph that loops by mistake.
        return {"configurable": {"thread_id": str(ticket.id)}, "recursion_limit": recursion_limit(ticket.max_steps)}

    def _deps(self, ticket: RunTicket, reporter: RunReporter) -> RunDeps:
        return RunDeps(
            run_id=ticket.id,
            org_id=ticket.org_id,
            bot_id=ticket.bot_id,
            thread_id=ticket.thread_id,
            limits=RunLimits(max_steps=ticket.max_steps, max_seconds=ticket.max_seconds),
            started_at=time.monotonic(),
            sessionmaker=self.sessionmaker,
            reporter=reporter,
            memory=self.memory,
            model_for=_once_per_model(lambda model_id: self.model_for(ticket.org_id, model_id, ticket.requester_id)),
            price_for=lambda model_id: self.price_for(ticket.org_id, model_id, ticket.requester_id),
            default_model=lambda local_agents: self.default_model(
                ticket.org_id,
                ticket.requester_id,
                local_agents=local_agents,
                chat=BotInChat(ticket.thread_id, ticket.bot_id),
            ),
            in_background=self.in_background,
            unstoppable=self.unstoppable,
            registry=self.registry,
            tool_timeout_seconds=self.settings.tool_timeout_seconds,
            approval_expiry=timedelta(hours=self.settings.approval_expiry_hours),
            settings=self.settings,
            start_runs=self.start,
            tool_access=self.tool_access,
            mcp=self.mcp,
            has_read=ticket.has_read,
            pictures=self.pictures,
            checkers=lambda worker_model, did_it_all: self.checkers_for(
                ticket.org_id, worker_model, did_it_all, ticket.requester_id
            ),
        )

    async def _execute(self, ticket: RunTicket, reporter: RunReporter, graph_input: Any) -> Outcome:
        """Run the graph until it ends or pauses. An answer that was already written and only being checked
        or fixed (ADR 0041) is saved whatever happened since: the run did its work."""
        deps = self._deps(ticket, reporter)
        outcome = await self._run_graph(ticket, deps, graph_input)
        while outcome.next_round:
            begun = await self._begin_round(ticket, reporter, outcome)
            if begun is None:
                outcome = Outcome("cancelled")
                break
            ticket, deps = begun, self._deps(begun, reporter)
            # Paused in `next_round`, or cut off by the clock in the middle of a step, which it does again.
            graph_input = Command(resume=True) if outcome.status == PAUSED_FOR_A_ROUND else None
            outcome = await self._run_graph(ticket, deps, graph_input)
        if outcome.status in ("failed", "cancelled") and await self._keep_answer(ticket, deps, outcome):
            return Outcome("cancelled") if outcome.status == "cancelled" else Outcome("succeeded")
        return outcome

    async def _begin_round(self, ticket: RunTicket, reporter: RunReporter, outcome: Outcome) -> RunTicket | None:
        """As many steps and as much time again (ADR 0054), and the chat says so. None: someone pressed Stop."""
        assert outcome.next_round is not None
        try:
            state = (await self._graph.aget_state(self._config(ticket))).values
            async with self.sessionmaker() as db:
                await run_event_service.lock_chat(db, ticket.thread_id)
                run = await round_service.begin(
                    db,
                    ticket.id,
                    outcome.next_round,
                    self.registry,
                    plan=state.get("plan", []),
                    worked_for=outcome.worked,
                    settings=self.settings,
                )
                if run is None:
                    return None
                reporter.add(db, "run_round", {"round": run.round, "of": ROUNDS})
                begun = replace(ticket, max_steps=run.max_steps)
                await db.commit()
        except asyncio.CancelledError:
            if await self._stop_was_requested(ticket.id):
                return None
            raise
        reporter.announce()
        return begun

    async def _after_time_ran_out(self, ticket: RunTicket, deps: RunDeps) -> int | None:
        """The round a run cut off by the clock goes on with. None: it stops, or it had its answer written."""
        snapshot = await self._graph.aget_state(self._config(ticket))
        state = cast(RunState, snapshot.values)
        if not snapshot.next or await answer_to_keep(state, deps, snapshot.next) is not None:
            return None
        return await may_go_on(deps, state)

    async def _keep_answer(self, ticket: RunTicket, deps: RunDeps, outcome: Outcome) -> bool:
        """Save the answer a run had when it failed or was stopped after writing it. False: it had none."""
        config = self._config(ticket)
        try:
            async with asyncio.timeout(KEEP_ANSWER_SECONDS):
                snapshot = await self._graph.aget_state(config)
                kept = await answer_to_keep(cast(RunState, snapshot.values), deps, snapshot.next)
                if kept is None:
                    return False
                if outcome.status == "failed":
                    logger.warning("Run %s: %s Saving the answer it had.", ticket.id, outcome.error)
                kept["stopped"] = outcome.status == "cancelled"  # Stop: it mentions bots, but starts none
                await self._graph.aupdate_state(config, kept, as_node=CHECK_NODE)
                await self._graph.ainvoke(None, config, context=deps, durability="sync")
        except Exception:
            logger.exception("Couldn't save the answer run %s had written", ticket.id)
            return False
        return True

    async def _run_graph(self, ticket: RunTicket, deps: RunDeps, graph_input: Any) -> Outcome:
        """One stretch of the run, and how long it took."""
        outcome = await self._until_it_stops(ticket, deps, graph_input)
        return replace(outcome, worked=time.monotonic() - deps.started_at)

    async def _until_it_stops(self, ticket: RunTicket, deps: RunDeps, graph_input: Any) -> Outcome:
        """Run the graph (from the start, or on from a pause) until it ends or pauses."""
        try:
            # The time limit counts working time only: waiting for a person doesn't use it up.
            async with asyncio.timeout(ticket.max_seconds):
                # "sync": each step is saved before the next starts, so a pause is always on disk.
                config = {
                    **self._config(ticket),
                    **await self.tracing.config_for(
                        org_id=ticket.org_id, bot_id=ticket.bot_id, thread_id=ticket.thread_id, run_id=ticket.id
                    ),
                }
                result = await self._graph.ainvoke(
                    graph_input, cast(RunnableConfig, config), context=deps, durability="sync", version="v2"
                )
        except RunStopped:
            return Outcome("cancelled")
        except asyncio.CancelledError:
            # Either Stop was pressed (stop_now) or the worker is shutting down. Then the run
            # stays `running`: its job goes back in the queue and it carries on after the restart.
            if await self._stop_was_requested(ticket.id):
                return Outcome("cancelled")
            raise
        except TimeoutError:
            # Out of time in the middle of a call that may have happened (an email that may be
            # out): a person checks, as after a restart, instead of the run just failing.
            if half_done := await self._unknown_outcome(ticket.id):
                return Outcome("needs_attention", f"{time_limit_message(ticket.max_seconds)} {half_done}")
            again = await self._after_time_ran_out(ticket, deps)
            return Outcome("failed", time_limit_message(ticket.max_seconds), code="limit", next_round=again)
        except GraphRecursionError:
            # Only a graph looping by mistake gets here (`recursion_limit` follows the step limit): a limit stop.
            logger.error("Run %s hit LangGraph's recursion limit", ticket.id)
            return Outcome("failed", LOOPED, code="limit")
        except NeedsAttention as error:
            return Outcome("needs_attention", str(error))
        except RunError as error:
            return Outcome("failed", str(error), code=getattr(error, "code", None))
        except Exception:
            logger.exception("Run %s failed", ticket.id)
            return Outcome("failed", SOMETHING_WENT_WRONG)
        if result.interrupts:
            paused_on = result.interrupts[0].value
            if "limit" in paused_on:  # its answer is saved: done, unless someone presses Continue
                return Outcome("succeeded", code="limit")
            if NEXT_ROUND in paused_on:
                return Outcome(PAUSED_FOR_A_ROUND, next_round=paused_on[NEXT_ROUND])
            if "taskIds" in paused_on:
                return Outcome("waiting_handoff", task_ids=tuple(str(task_id) for task_id in paused_on["taskIds"]))
            if "localTurnId" in paused_on:
                return Outcome("waiting_desktop", local_turn_id=str(paused_on["localTurnId"]))
            return Outcome("waiting_approval", approval_id=str(paused_on["approvalId"]))
        return Outcome("succeeded", asked_in_own_chat=_asked_in_own_chat(result.value))

    async def _finish(self, ticket: RunTicket, reporter: RunReporter, outcome: Outcome) -> None:
        """Save how this stretch ended, with its event, in one transaction. A run that ended also
        ends its task (if it was a child) and cancels its own open tasks; what that resumes is
        deferred in the same transaction, and what it stops is stopped after the commit."""
        aftermath = task_service.Aftermath()
        ended = False
        async with self.sessionmaker() as db:
            await round_service.add_worked(db, ticket.id, outcome.worked)
            if outcome.status == "waiting_handoff":
                # The UPDATE takes the run's row lock, so a task ending at this moment either sees
                # the run paused (and resumes it) or leaves it to `resume_if_ready` here.
                if await run_service.pause_run(db, ticket.id, status="waiting_handoff"):
                    data = {"status": "waiting_handoff", "taskIds": list(outcome.task_ids)}
                    reporter.add(db, "run_waiting_handoff", data)
                    if (ready := await task_service.resume_if_ready(db, ticket.id)) is not None:
                        await self.resume(db, ready)
            elif outcome.status == "waiting_desktop":
                # As for handoffs: the UPDATE takes the run's row lock, which ending a turn takes first,
                # so a turn that ends at this moment either sees the run paused (and resumes it) or has
                # ended already, and the run resumes here.
                if await run_service.pause_run(db, ticket.id, status="waiting_desktop"):
                    waiting: dict[str, Any] = {"status": "waiting_desktop", "localTurnId": outcome.local_turn_id}
                    reporter.add(db, "run_waiting_desktop", waiting)
                    if await local_turn_service.has_ended(db, ticket.id) and (run := await db.get(Run, ticket.id)):
                        await self.resume(db, run)
            elif outcome.status == "waiting_approval" and outcome.approval_id:
                if await run_service.pause_run(db, ticket.id, status="waiting_approval"):
                    view = await approval_service.view_by_id(db, uuid.UUID(outcome.approval_id))
                    approval = approval_service.approval_json(view, self.registry)
                    reporter.add(db, "approval_requested", {"approval": approval})
                    await self.tell(db, "approval", uuid.UUID(outcome.approval_id), ticket.org_id)
            elif outcome.status == "needs_attention":
                if await run_service.pause_run(db, ticket.id, status="needs_attention", error=outcome.error):
                    reporter.add(db, "run_needs_attention", {"status": "needs_attention", "error": outcome.error})
                    await self._tell_it_is_stuck(db, ticket.id, ticket.org_id)
            elif await run_service.finish_run(
                db, ticket.id, status=outcome.status, error=outcome.error, code=outcome.code
            ):
                ended = True
                if outcome.status == "failed":
                    failed: dict[str, Any] = {"status": "failed", "error": outcome.error}
                    if outcome.code:
                        failed["code"] = outcome.code
                    reporter.add(db, "run_failed", failed)
                    await self.tell(db, "failed", ticket.id, ticket.org_id)
                else:
                    code = {"code": outcome.code} if outcome.code else {}
                    reporter.add(db, "run_finished", {"status": outcome.status, **code})
                    if outcome.status == "succeeded":
                        await self.tell(db, "finished", ticket.id, ticket.org_id)
                aftermath = await task_service.run_ended(
                    db, ticket.id, status=outcome.status, error=outcome.error, code=outcome.code
                )
                for parent in aftermath.resume:
                    await self.resume(db, parent)
                await local_turn_service.run_ended(db, ticket.id)  # a turn still open is cancelled
                await follow_up_service.show_unanswered(db, ticket.id)
                await self._settle_parked_parent(db, ticket.id)
            await db.commit()
        reporter.announce()
        if outcome.status == "waiting_approval" and outcome.approval_id:
            self.in_background(self._second_opinion(ticket, reporter, uuid.UUID(outcome.approval_id)))
        for child_id in aftermath.stop:
            await self.stop(child_id)
        if ended:  # its own short transaction: a summary is never worth failing a run's end for
            await self._log_failure(self._summarize_if_due(ticket))
            await self.learn_from(ticket.id)
            if outcome.asked_in_own_chat:
                await self._log_failure(self._offer_if_a_habit(ticket))

    async def _second_opinion(self, ticket: RunTicket, reporter: RunReporter, approval_id: uuid.UUID) -> None:
        """Another AI holds the action against the request while people already see the approval (ADR 0041).
        They hear about it only when something looks wrong."""
        state = (await self._graph.aget_state(self._config(ticket))).values
        kept = taught_in(cast(RunState, state))
        taught, model_id = [*kept.everyone, *kept.own], state.get("model_id", "")
        if not await second_opinion(self._deps(ticket, reporter), approval_id, model_id, taught=taught):
            return
        async with self.sessionmaker() as db:
            view = await approval_service.view_by_id(db, approval_id)
        await reporter.send("approval_opinion", {"approval": approval_service.approval_json(view, self.registry)})

    async def _summarize_if_due(self, ticket: RunTicket) -> None:
        """Queue the chat's summary once enough messages fell out of what runs read (ADR 0019)."""
        async with self.sessionmaker() as db:
            if await history_service.summary_due(db, ticket.thread_id):
                await self.queue.defer(summarize_job(ticket.thread_id, ticket.bot_id), db=db)
                await db.commit()

    async def learn_from(self, run_id: uuid.UUID) -> None:
        """Queue a look at this run when somebody corrected the bot in it (ADR 0062): BotDesk may ask them whether
        it should always work that way. For a run that goes on, its end does this. Never worth failing what was
        done already: the undo, or the run's end."""
        if self.enabled:
            await self._log_failure(self._suggest_if_corrected(run_id))

    async def _suggest_if_corrected(self, run_id: uuid.UUID) -> None:
        async with self.sessionmaker() as db:
            if await lesson_signals.was_corrected(db, run_id):
                await self.queue.defer(suggest_job(run_id), db=db)
                await db.commit()

    async def _offer_if_a_habit(self, ticket: RunTicket) -> None:
        """Ask the person whether the bot should do by itself what they keep asking for (ADR 0065)."""
        if ticket.requester_id is None:
            return
        async with self.sessionmaker() as db:
            now = utcnow()
            seen = await offer_signals.habit(
                db, ticket.id, thread_id=ticket.thread_id, person_id=ticket.requester_id, now=now
            )
            bot = await run_service.bot_now(db, ticket.id) if seen else None
        # It may ask a provider which models there are, so nothing is open meanwhile.
        if seen is None or bot is None or not await self._can_start_by_itself(ticket, bot):
            return
        async with self.sessionmaker() as db:
            if await offer_service.offer(db, seen, now=now) is None:
                return
            await db.commit()
        self.bus.announce(ticket.thread_id)

    async def _can_start_by_itself(self, ticket: RunTicket, bot: run_service.BotNow) -> bool:
        """Whether a routine of this person's with this bot would find a model."""
        deps = self._deps(ticket, self._reporter(ticket))
        try:
            await models_to_start_with(deps, bot.model_id, bot.backup_model_id, their_plan_too=False)
        except NoModel:
            return False
        return True

    async def _unknown_outcome(self, run_id: uuid.UUID) -> str | None:
        async with self.sessionmaker() as db:
            return await tool_execution_service.unknown_outcome(db, run_id)

    async def _stop_was_requested(self, run_id: uuid.UUID) -> bool:
        async with self.sessionmaker() as db:
            return await run_service.stop_requested(db, run_id)

    # Helpers

    def _reporter(self, ticket: RunTicket) -> RunReporter:
        return RunReporter(self.sessionmaker, self.bus, ticket.org_id, ticket.thread_id, ticket.id)

    @staticmethod
    async def _log_failure(work: Coroutine[Any, Any, None]) -> None:
        try:
            await work
        except Exception:
            logger.exception("Background work failed")


# LangGraph's own loop limit, in graph steps (nodes). A model step with tool calls takes about 5 per call
# (prepare, approval, re-check, run, finish), and a step may make several calls: so it follows the run's
# step limit, generously. The step and time limits are the real guards; this one only stops a graph that
# loops by mistake (`LOOPED`).
GRAPH_STEPS_PER_MODEL_STEP = 50
GRAPH_STEPS_TO_START = 50
LOOPED = "This run went round more times than its limits allow, so it stopped. Continue picks it up."


def _asked_in_own_chat(state: RunState) -> bool:
    """Read from what the run knows, so that a routine, an event or a teammate costs no look at the database."""
    asked = (state.get("history") or [{}])[-1]
    return bool(asked.get("fromPerson")) and not state.get("group") and not state.get("guest")


def _started(ticket: RunTicket) -> dict[str, Any]:
    """`run_started`'s data. `requesterId`: the person it works for, who alone may continue it or try it again."""
    who = {"requesterId": str(ticket.requester_id)} if ticket.requester_id else {}
    return {"botId": str(ticket.bot_id), **who}


def recursion_limit(max_steps: int) -> int:
    return GRAPH_STEPS_TO_START + max_steps * GRAPH_STEPS_PER_MODEL_STEP


def settle_turn_job(turn_id: uuid.UUID) -> Job:
    key = f"settle-local-turn:{turn_id}"  # one at a time, and at most one waiting
    return Job(SETTLE_LOCAL_TURN, {"turn_id": str(turn_id)}, lock=key, queueing_lock=key)


def run_job(run_id: uuid.UUID, thread_id: uuid.UUID) -> Job:
    """The job that moves a run forward. Runs in one chat share a lock, so they take turns in order."""
    return Job(
        RUN_BOT,
        {"run_id": str(run_id), "thread_id": str(thread_id)},
        lock=run_lock(thread_id),
        queueing_lock=run_key(run_id),
    )


def _once_per_model(
    model_for: Callable[[str], Awaitable[BaseChatModel]],
) -> Callable[[str], Awaitable[BaseChatModel]]:
    """Look each model up once per stretch of a run, not at every step: a lookup reads the
    organization's keys from the database (a round trip each time)."""
    models: dict[str, BaseChatModel] = {}

    async def cached(model_id: str) -> BaseChatModel:
        if model_id not in models:
            models[model_id] = await model_for(model_id)
        return models[model_id]

    return cached


def checkpoint_pool(url: str, *, idle_check: IdleCheck | None = None) -> AsyncConnectionPool[AsyncConnection[DictRow]]:
    """The checkpoints' small pool of their own (not opened yet). A connection that sat idle is
    tested before use, so one that Neon closed while suspended is replaced, not handed to a run."""
    idle_check = idle_check or IdleCheck()
    return AsyncConnectionPool(
        url,
        min_size=1,
        max_size=3,
        open=False,
        configure=idle_check.configure,
        check=idle_check.check,
        reset=idle_check.reset,
        max_lifetime=POOL_MAX_LIFETIME_SECONDS,
        max_idle=POOL_MAX_LIFETIME_SECONDS,
        # LangGraph needs autocommit and dict rows.
        kwargs={"autocommit": True, "row_factory": dict_row, **postgres_connect_args(url)},
    )


@asynccontextmanager
async def checkpointer_for(settings: Settings) -> AsyncIterator[BaseCheckpointSaver[Any]]:
    """Postgres checkpoints (a small pool of their own, on the direct address), or in memory for SQLite."""
    if not settings.uses_postgres:
        yield InMemorySaver()
        return
    pool = checkpoint_pool(settings.direct_url)
    await pool.open()
    try:
        checkpointer = AsyncPostgresSaver(pool)
        await checkpointer.setup()  # creates its tables the first time; quick after that
        yield checkpointer
    finally:
        await pool.close()
