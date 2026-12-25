"""A long job goes on by itself (ADR 0054 §2): a run at its step or time limit whose plan isn't done gets as much
again, a few times, instead of waiting for somebody to press Continue. Only while it gets somewhere: a round in
which nothing got done is the last one."""

import uuid
from collections.abc import Mapping, Sequence

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import Settings
from src.models import Bot, Run
from src.plugins.registry import ToolRegistry
from src.runtime.limits import ROUNDS
from src.runtime.loop_guard import IN_A_ROW
from src.services.tool_execution_service import declared_risks


async def next_round(
    db: AsyncSession,
    run_id: uuid.UUID,
    registry: ToolRegistry,
    *,
    plan: Sequence[Mapping[str, str]],
    failures: int,
    working_for: float,
) -> int | None:
    """The round this run may go on with now that it's at its limit, or None: it stops here. `failures`: how many
    of its last calls failed, one after the other. `working_for`: seconds in this stretch, which no row has yet."""
    run = await db.get(Run, run_id)
    bot = await db.get(Bot, run.bot_id) if run else None
    if run is None or bot is None:
        return None
    limited_by_a_person = bot.max_steps or bot.max_minutes
    if not bot.carries_on or limited_by_a_person or run.stop_requested or run.round >= ROUNDS:
        return None
    if failures >= IN_A_ROW or all(step["status"] == "done" for step in plan):
        return None
    if run.worked_seconds + working_for >= run.max_seconds * ROUNDS:
        return None  # it paused often, and each stretch had the whole time again: together that's its share
    return run.round + 1 if await _got_done(db, run_id, registry, plan) > run.round_progress else None


async def begin(
    db: AsyncSession,
    run_id: uuid.UUID,
    number: int,
    registry: ToolRegistry,
    *,
    plan: Sequence[Mapping[str, str]],
    worked_for: float,
    settings: Settings,
) -> Run | None:
    """Give the run its next round. None: it was stopped meanwhile. Safe to run twice with the same number (a
    restart in between). The caller commits."""
    changed = await db.scalar(
        update(Run)
        .where(Run.id == run_id, Run.status == "running", Run.stop_requested.is_(False))
        .values(
            round=number,
            round_progress=await _got_done(db, run_id, registry, plan),
            worked_seconds=Run.worked_seconds + round(worked_for),
            max_steps=Run.steps_used + settings.run_max_steps,
        )
        .returning(Run)
    )
    if changed is not None:
        await db.refresh(changed)
    return changed


async def add_worked(db: AsyncSession, run_id: uuid.UUID, seconds: float) -> None:
    """Count the time of a stretch that ended. The caller commits."""
    if whole := round(seconds):
        await db.execute(update(Run).where(Run.id == run_id).values(worked_seconds=Run.worked_seconds + whole))


async def _got_done(
    db: AsyncSession, run_id: uuid.UUID, registry: ToolRegistry, plan: Sequence[Mapping[str, str]]
) -> int:
    """How much the run has got done since it began: ticked steps of its plan, and calls that changed something.
    Reading alone doesn't count: a bot can read for ever without getting anywhere."""
    calls = await declared_risks(db, run_id, registry, statuses=("succeeded",))
    return sum(risk != "read" for risk in calls) + sum(step["status"] == "done" for step in plan)
