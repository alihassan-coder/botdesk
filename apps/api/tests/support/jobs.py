"""The in-process jobs, for tests that press something while a run is going. The in-memory test database has one
connection: a run that is going shares it with the test's own requests, which now and then breaks one of them ("cannot
commit transaction - SQL statements in progress") or takes back what the run was saving."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import cast

from src.jobs.local import LocalQueue
from src.runtime.runner import RunManager, run_job


@asynccontextmanager
async def jobs_held(runs: RunManager) -> AsyncIterator[None]:
    """No job starts inside the block; they all do at its end."""
    queue = cast(LocalQueue, runs.queue)
    assert queue._env is not None
    queue._started = False
    try:
        yield
    finally:
        await queue.start(queue._env)


async def until_it_pauses(runs: RunManager, run_id: str) -> None:
    """Until this run's job has ended (it waits for someone, or is done), without asking the database."""
    queue = cast(LocalQueue, runs.queue)
    key = run_job(uuid.UUID(run_id), uuid.UUID(run_id)).queueing_lock
    async with asyncio.timeout(20):
        while key in queue._waiting or key in queue._running:  # noqa: ASYNC110 - the queue has no event for it
            await asyncio.sleep(0.01)
