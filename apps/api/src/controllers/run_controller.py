"""Handles run requests: look at a run, stop it, continue one that stopped at its limit, try one again,
answer one that needs attention, or say how one that waits for its requester's computer goes on (ADR 0040)."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import Access
from src.core.config import Settings
from src.core.database import utcnow
from src.core.errors import Forbidden
from src.models import LocalTurn, Run
from src.runtime.runner import RunManager
from src.runtime.tool_pipeline import finished_event
from src.schemas.run import ResolveIn, RunOut, SwitchModelIn
from src.services import (
    local_turn_service,
    local_turn_waits,
    provider_service,
    run_event_service,
    run_retry_service,
    run_service,
)

REQUESTER_DECIDES = "Only the person who asked for this can change how it goes on: it works on their computer."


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
    if await run_retry_service.carry_on(
        db,
        run,
        user_id=access.user.id,
        saved_step=await runs.has_saved_step(run.id),
        registry=runs.registry,
        settings=settings,
    ):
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


async def switch_local_turn(
    db: AsyncSession, access: Access, runs: RunManager, run_id: uuid.UUID, body: SwitchModelIn, settings: Settings
) -> RunOut:
    """Use another model for a run whose local turn waits (ADR 0040). The choice, the turn's change and the job
    that resumes the run (for an API model) are saved in one transaction."""
    run = await _its_requesters_run(db, access, run_id)
    await provider_service.require_usable_model(db, access.org.id, body.model_id, settings, member_id=access.user.id)
    turn, resume = await local_turn_waits.switch(db, run, model_id=body.model_id, now=utcnow())
    if resume is not None:
        await runs.resume(db, resume)
    return await _with_its_turn(db, runs, run, turn)


async def carry_on_local_turn(db: AsyncSession, access: Access, runs: RunManager, run_id: uuid.UUID) -> RunOut:
    """Its plan's limit was reached too often to go on by itself: its requester says it may."""
    run = await _its_requesters_run(db, access, run_id)
    turn = await local_turn_waits.carry_on(db, run, utcnow())
    return await _with_its_turn(db, runs, run, turn)


async def _its_requesters_run(db: AsyncSession, access: Access, run_id: uuid.UUID) -> Run:
    run = await run_service.get_run(db, org_id=access.org.id, user_id=access.user.id, run_id=run_id)
    if run.requester_id != access.user.id:
        raise Forbidden(REQUESTER_DECIDES)
    return run


async def _with_its_turn(db: AsyncSession, runs: RunManager, run: Run, turn: LocalTurn) -> RunOut:
    wake = [run.thread_id, *([turn.desktop_id] if turn.desktop_id else [])]
    views = await local_turn_service.views_for_runs(db, [run])
    out = run_service.run_out(run, local_turn=views.get(run.id))
    if turn.state == "parked":  # perhaps only for an approved call, which is made now
        await runs.settle_local_turn(db, turn.id)
    await db.commit()
    for key in wake:
        runs.bus.announce(key)
    return out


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
