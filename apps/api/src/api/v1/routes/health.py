from fastapi import APIRouter, status
from sqlalchemy import text

from src.api.deps import Db, Runs
from src.core.errors import Unavailable
from src.jobs.waking import WHAT_TO_DO, WakingQueue
from src.schemas.health import AlarmIn

router = APIRouter(tags=["health"])


@router.get("/health")
async def health() -> dict[str, str]:
    """For uptime checks: the API is up. It doesn't ask the database, so asking often doesn't keep one
    awake that counts its hours (ADR 0061)."""
    return {"status": "ok"}


@router.get("/health/database")
async def database_health(db: Db) -> dict[str, str]:
    """For deploys and container health checks: the API can also reach the database."""
    await db.execute(text("select 1"))
    return {"status": "ok"}


@router.get("/health/worker")
async def worker_health(runs: Runs) -> dict[str, str]:
    """For uptime checks and the chat's "bots are paused" notice: a worker is taking jobs. The API can
    be up without one (WORKER_MODE=separate), and then no bot replies: 503, code `worker_stopped`. A server
    whose worker sleeps (ADR 0061) also says why its worker may not sleep yet, and wakes one that is missed."""
    queue = runs.queue
    if not await queue.worker_running():
        hint = f" {WHAT_TO_DO}" if runs.settings.worker_sleeps else ""
        raise Unavailable(f"No worker is running, so bots can't reply.{hint}", code="worker_stopped")
    why = await queue.why_it_stays_on() if isinstance(queue, WakingQueue) else None
    return {"status": "ok"} | ({"staysOn": why} if why else {})


@router.post("/health/worker/alarm", status_code=status.HTTP_204_NO_CONTENT)
async def alarm_came_back(runs: Runs, body: AlarmIn) -> None:
    """The web service heard a worker's test alarm and switched the worker on with it (ADR 0061). Only it calls this,
    and what it hands back is the credential: any other mark does nothing, and the answer doesn't say so."""
    if isinstance(runs.queue, WakingQueue):
        await runs.queue.came_back(body.mark)
