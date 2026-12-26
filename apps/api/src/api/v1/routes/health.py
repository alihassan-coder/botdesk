from fastapi import APIRouter
from sqlalchemy import text

from src.api.deps import Db, Runs
from src.core.errors import Unavailable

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
    be up without one (WORKER_MODE=separate), and then no bot replies: 503, code `worker_stopped`."""
    if not await runs.queue.worker_running():
        raise Unavailable("No worker is running, so bots can't reply.", code="worker_stopped")
    return {"status": "ok"}
