"""Puts the run manager, the job queue and the live-events listener together for one process
(ADR 0013). The API calls it with `role="api"`, `python -m src.worker` with `role="worker"`.

| Database | WORKER_MODE | API process | Worker process |
|---|---|---|---|
| SQLite | (any) | in-process queue, jobs run here | not used |
| Postgres | embedded | procrastinate worker here + LISTEN for events | not needed |
| Postgres | separate | adds jobs only + LISTEN for events | procrastinate worker |
"""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Literal

from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.channels.inbox import Inbox
from src.channels.listener import Listener
from src.channels.outbox import Pump
from src.core.config import Settings
from src.core.database import is_in_memory
from src.core.secrets import SecretBox
from src.jobs.local import LocalQueue
from src.jobs.postgres import SHUTDOWN_SECONDS, ProcrastinateQueue
from src.jobs.queue import JobEnv
from src.jobs.tasks import JOBS
from src.runtime.event_bus import listen_to_postgres
from src.runtime.memory import MemoryService
from src.runtime.runner import RunManager, checkpointer_for
from src.services.email_service import EmailSender
from src.services.model_catalog import ModelCatalog

logger = logging.getLogger(__name__)

Role = Literal["api", "worker"]


@asynccontextmanager
async def background(
    settings: Settings,
    sessionmaker: async_sessionmaker[AsyncSession],
    memory: MemoryService,
    secrets: SecretBox,
    catalog: ModelCatalog | None = None,
    *,
    role: Role = "api",
    shutdown_seconds: float = SHUTDOWN_SECONDS,
    emails: Callable[[], EmailSender] | None = None,
) -> AsyncIterator[JobEnv]:
    """Yields the process's `JobEnv` (its run manager and queue). In the API with an embedded
    worker, and on SQLite, jobs run in the background until the block ends. A worker process
    runs its worker itself: `queue.run_worker(env, …, own_signals=True)`."""
    if not settings.uses_postgres:
        if role == "worker" or settings.worker_mode == "separate":
            raise RuntimeError("WORKER_MODE=separate and `python -m src.worker` need Postgres (DATABASE_URL).")
        async with _in_process(settings, sessionmaker, memory, secrets, catalog, emails) as env:
            yield env
        return

    queue = ProcrastinateQueue(settings, JOBS, shutdown_seconds=shutdown_seconds)
    runs_here = role == "worker" or settings.worker_mode == "embedded"
    await queue.open()
    tasks: list[asyncio.Task[None]] = []
    try:
        # Only a process that executes runs needs their checkpoints.
        async with checkpointer_for(settings) if runs_here else contextlib.nullcontext(InMemorySaver()) as checkpointer:
            runs = RunManager(
                settings=settings,
                sessionmaker=sessionmaker,
                checkpointer=checkpointer,
                memory=memory,
                secrets=secrets,
                queue=queue,
                catalog=catalog,
            )
            env = JobEnv(runs=runs, queue=queue, sessionmaker=sessionmaker, settings=settings, emails=emails)
            try:
                if role == "api":
                    # Streams in this process hear about events other processes save.
                    tasks.append(asyncio.create_task(listen_to_postgres(settings.direct_url, runs.bus)))
                if runs_here:
                    queue.bind(env)
                    await runs.recover_after_restart()
                if runs_here:
                    tasks += _channels(runs, hears_others=role == "api")
                if role == "api" and runs_here:
                    worker = queue.run_worker(env, concurrency=settings.worker_concurrency)
                    tasks.append(asyncio.create_task(worker, name="job worker"))
                yield env
            finally:
                # Cancelling the worker stops it gracefully: running jobs get a few seconds, then
                # they're aborted and put back in the queue for the next start.
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                await runs.close()
    finally:
        await queue.close()


def _channels(runs: RunManager, *, hears_others: bool = True) -> list[asyncio.Task[None]]:
    """Slack: a line for each organization's app, and what wakes its outbox (ADR 0063). Not where the worker sleeps: it
    would never fall asleep with a line open. `hears_others`: this process's bus hears what other processes save."""
    if runs.settings.worker_sleeps:
        return []
    tasks = [
        asyncio.create_task(Listener(runs, Inbox(runs)).run(), name="slack listener"),
        asyncio.create_task(Pump(runs).run(), name="slack pump"),
    ]
    if not hears_others:
        tasks.append(asyncio.create_task(_hear_the_api(runs), name="slack hears the api"))
    return tasks


async def _hear_the_api(runs: RunManager) -> None:
    """What the API saves (a yes in the browser) has to reach Slack too. A worker of its own listens for that from the
    moment an organization uses Slack, and not before: the connection asks the database something every minute."""
    await runs.channels.used.wait()
    await listen_to_postgres(runs.settings.direct_url, runs.bus)


@asynccontextmanager
async def _in_process(
    settings: Settings,
    sessionmaker: async_sessionmaker[AsyncSession],
    memory: MemoryService,
    secrets: SecretBox,
    catalog: ModelCatalog | None,
    emails: Callable[[], EmailSender] | None = None,
) -> AsyncIterator[JobEnv]:
    """SQLite: jobs are asyncio tasks in this process, and nothing survives a restart."""
    queue = LocalQueue(JOBS)
    async with checkpointer_for(settings) as checkpointer:
        runs = RunManager(
            settings=settings,
            sessionmaker=sessionmaker,
            checkpointer=checkpointer,
            memory=memory,
            secrets=secrets,
            queue=queue,
            catalog=catalog,
        )
        env = JobEnv(runs=runs, queue=queue, sessionmaker=sessionmaker, settings=settings, emails=emails)
        await runs.recover_after_restart()
        # Not on an in-memory database (tests): it has a single connection, which a timer firing
        # mid-test would share with the test's own transaction.
        alone = is_in_memory(settings.sqlalchemy_url)
        await queue.start(env, periodic=not alone)
        slack = [] if alone else _channels(runs)
        try:
            yield env
        finally:
            for task in slack:
                task.cancel()
            await asyncio.gather(*slack, return_exceptions=True)
            await queue.close()
            await runs.close()
