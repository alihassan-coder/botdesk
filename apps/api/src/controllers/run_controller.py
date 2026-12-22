"""Handles run requests: look at a run, stop it, continue one that stopped at its limit, try one again,
or answer one that needs attention."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import Access
from src.core.config import Settings
from src.runtime.runner import RunManager
from src.runtime.tool_pipeline import finished_event
from src.schemas.run import ResolveIn, RunOut
from src.services import run_event_service, run_retry_service, run_service


async def get_run(db: AsyncSession, access: Access, run_id: uuid.UUID) -> RunOut:
    run = await run_service.get_run(db, org_id=access.org.id, user_id=access.user.id, run_id=run_id)
    return run_service.run_out(run)


async def cancel_run(db: AsyncSession, access: Access, runs: RunManager, run_id: uuid.UUID) -> RunOut:
    """Stop a run (`RunManager.stop`). Stopping one that already ended changes nothing. A paused
    run stops at once: its pending approval expires, and the tasks it handed off are cancelled.
    Stopping a task's child fails only that task."""
    run = await run_service.get_run(db, org_id=access.org.id, user_id=access.user.id, run_id=run_id)
    await db.commit()  # end this read before the stop's own transaction
    await runs.stop(run.id)
    await db.refresh(run)
    return run_service.run_out(run)


async def continue_run(
    db: AsyncSession, access: Access, runs: RunManager, run_id: uuid.UUID, settings: Settings
) -> RunOut:
    """Continue, on a run that stopped at its limit: it goes on from where it stopped. Only for the person it
    works for. The run and its job are saved in one transaction."""
    run = await run_service.get_run(db, org_id=access.org.id, user_id=access.user.id, run_id=run_id)
    saved_step = await runs.has_saved_step(run.id)
    if await run_service.continue_run(db, run, user_id=access.user.id, settings=settings):
        if not saved_step:  # its last step is gone (a restart, on SQLite): it would start from nothing
            await run_retry_service.refuse_to_repeat(db, run, runs.registry)
        await runs.start(db, [run])
    await db.commit()
    runs.bus.announce(run.thread_id)
    return run_service.run_out(run)


async def retry_run(
    db: AsyncSession, access: Access, runs: RunManager, run_id: uuid.UUID, settings: Settings
) -> RunOut:
    """Try again, on a run that failed or was stopped: the run that answers now (this one again, or a new
    one). Only for the person it works for, like Continue. The run and its job are saved in one transaction."""
    run = await run_service.get_run(db, org_id=access.org.id, user_id=access.user.id, run_id=run_id)
    again = await run_retry_service.try_again(
        db,
        run,
        user_id=access.user.id,
        saved_step=await runs.has_saved_step(run.id),
        registry=runs.registry,
        settings=settings,
    )
    if again.start:
        await runs.start(db, [again.run])
    await db.commit()
    runs.bus.announce(run.thread_id)
    return run_service.run_out(again.run)


async def send_now(db: AsyncSession, access: Access, runs: RunManager, run_id: uuid.UUID) -> RunOut:
    """Send now, for a message waiting its turn: marked in one statement, so a bot taking its
    messages at the same moment either sees it or leaves it to start in its turn."""
    run = await run_service.get_run(db, org_id=access.org.id, user_id=access.user.id, run_id=run_id)
    await run_service.send_now(db, run, user_id=access.user.id)
    await db.commit()
    runs.bus.announce(run.thread_id)
    return run_service.run_out(run)


async def resolve_run(db: AsyncSession, access: Access, runs: RunManager, run_id: uuid.UUID, body: ResolveIn) -> RunOut:
    """It was done / It wasn't done, for a run that needs attention. The answer, its tool line
    (`tool_finished` with the real status) and the job that resumes the run are saved in one
    transaction, like an approval's decision. The resumed run reads the answer; the call never
    runs again."""
    run = await run_service.get_run(db, org_id=access.org.id, user_id=access.user.id, run_id=run_id)
    call = await run_service.resolve_attention(db, run, user_id=access.user.id, done=body.outcome == "done")
    run_event_service.add_event(
        db,
        org_id=run.org_id,
        thread_id=run.thread_id,
        run_id=run.id,
        kind="tool_finished",
        data=finished_event(call.id, call.tool_name, result=call.result, error=call.error),
    )
    await runs.resume(db, run)
    await db.commit()
    runs.bus.announce(run.thread_id)
    return run_service.run_out(run)
