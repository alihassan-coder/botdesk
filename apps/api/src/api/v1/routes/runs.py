import uuid

from fastapi import APIRouter

from src.api.deps import AppSettings, Db, OrgAccess, Runs
from src.controllers import run_controller
from src.schemas.run import ResolveIn, RunOut, SwitchModelIn

router = APIRouter(prefix="/orgs/{org_id}/runs", tags=["runs"])


@router.get("/{run_id}")
async def get_run(run_id: uuid.UUID, access: OrgAccess, db: Db) -> RunOut:
    """One run: its status, limits and error, if any."""
    return await run_controller.get_run(db, access, run_id)


@router.post("/{run_id}/send-now")
async def send_now(run_id: uuid.UUID, access: OrgAccess, db: Db, runs: Runs) -> RunOut:
    """Send now, for your message waiting its turn: the bot working in the chat reads it at its next
    step (ADR 0022). 403 unless you sent it; 409 once it isn't waiting any more."""
    return await run_controller.send_now(db, access, runs, run_id)


@router.post("/{run_id}/cancel")
async def cancel_run(run_id: uuid.UUID, access: OrgAccess, db: Db, runs: Runs) -> RunOut:
    """Stop button. A queued run is cancelled at once; a running one stops within moments."""
    return await run_controller.cancel_run(db, access, runs, run_id)


@router.post("/{run_id}/continue")
async def continue_run(run_id: uuid.UUID, access: OrgAccess, db: Db, runs: Runs, settings: AppSettings) -> RunOut:
    """Continue a run that stopped at its limit: it goes on from where it stopped, with as many steps
    again. 409 unless it stopped at its limit and is still the newest run in its chat."""
    return await run_controller.continue_run(db, access, runs, run_id, settings)


@router.post("/{run_id}/local-turn/switch")
async def switch_local_turn(
    run_id: uuid.UUID, body: SwitchModelIn, access: OrgAccess, db: Db, runs: Runs, settings: AppSettings
) -> RunOut:
    """Use another model, for a run whose local turn waits (ADR 0040): another local agent of yours takes the
    turn, or an API model does the rest of the run. 403 unless you asked for the run; 409 once it isn't waiting
    any more, or when that agent isn't ready on any of your computers."""
    return await run_controller.switch_local_turn(db, access, runs, run_id, body, settings)


@router.post("/{run_id}/resolve")
async def resolve_run(run_id: uuid.UUID, body: ResolveIn, access: OrgAccess, db: Db, runs: Runs) -> RunOut:
    """Answer a run that needs attention: was the call it stopped on done (`done`) or not
    (`not_done`)? The run then carries on. 409 unless it waits for this answer (one answer wins)."""
    return await run_controller.resolve_run(db, access, runs, run_id, body)
