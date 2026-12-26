"""Handles Undo (ADR 0051): check who asks, undo one after the other, then tell the chat.

The request's own database connection is given back before an app is asked: each step here is a short
transaction of its own. Whatever is left out (no time, a crash) can be asked for again."""

import time
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import Access
from src.core.database import as_utc, utcnow
from src.models import ToolExecution
from src.runtime import undoing
from src.runtime.runner import RunManager
from src.schemas.undo import UndoerOut, UndoIn, UndoOut, UndoResultOut
from src.services import undo_service
from src.services.undo_marks import SETTLED, SOMEONE, plain_line
from src.services.undo_service import Asked

SECONDS = 50.0  # for all of them: a request can't take longer than a browser waits
NO_TIME = "There was no time left for this one. Press Undo again."


async def undo(db: AsyncSession, access: Access, runs: RunManager, body: UndoIn) -> UndoOut:
    user_id = access.user.id
    asked = await undo_service.asked_for(
        db, org_id=access.org.id, user_id=user_id, action_ids=body.action_ids, registry=runs.registry
    )
    thread_id = asked[0].run.thread_id
    await db.commit()

    answers = {one.call.id: one.answer for one in asked if one.answer is not None}
    until = time.monotonic() + SECONDS
    for one in asked:
        if one.call.id not in answers and (said := await _undo(db, runs, one, user_id, until)):
            answers[one.call.id] = said
    calls = await undo_service.tell(db, thread_id=thread_id, action_ids=body.action_ids, registry=runs.registry)
    await db.commit()
    runs.bus.announce(thread_id)
    for run_id in dict.fromkeys(call.run_id for call, _ in calls if call.undo_state == "undone"):
        await runs.learn_from(run_id)
    return _answer(body, answers, calls)


async def _undo(
    db: AsyncSession, runs: RunManager, one: Asked, user_id: uuid.UUID, until: float
) -> tuple[str, str] | None:
    """What to say about this one, if its record doesn't."""
    left = until - time.monotonic()
    if left < 1:
        return "failed", NO_TIME
    now = utcnow()
    why = await undo_service.not_yet(db, one)
    mine = why is None and await undo_service.claim(db, one.call.id, user_id=user_id, now=now)
    await db.commit()
    if not mine:
        return why
    seconds = min(undoing.SECONDS, left)
    state, detail = await undoing.undo_call(
        one.call, one.run, registry=runs.registry, access=runs.tool_access, seconds=seconds
    )
    await undo_service.settle(db, one.call.id, state=state, detail=detail, user_id=user_id, claimed_at=now)
    await db.commit()
    return None


def _answer(
    body: UndoIn, answers: dict[uuid.UUID, tuple[str, str]], calls: list[tuple[ToolExecution, str | None]]
) -> UndoOut:
    found = {call.id: call for call, _ in calls}
    results = []
    for action_id in dict.fromkeys(body.action_ids):
        call = found.get(action_id)
        if call is not None and call.undo_state in SETTLED:
            state, detail = str(call.undo_state), call.undo_detail
        elif action_id in answers:
            state, detail = answers[action_id]
        elif call is not None and call.undo_state == "failed":
            state, detail = "failed", call.undo_detail
        else:
            state, detail = "failed", undo_service.BEING_UNDONE
        results.append(UndoResultOut.model_validate({"action_id": action_id, "state": state, "detail": detail}))
    settled = [(call, name) for call, name in calls if call.undo_state in SETTLED and call.undo_at is not None]
    if not settled:
        return UndoOut(results=results)
    last, name = max(settled, key=lambda one: as_utc(one[0].undo_at or utcnow()))
    by = UndoerOut(id=last.undo_by if name is not None else None, name=plain_line(name or SOMEONE, 80))
    return UndoOut(results=results, by=by, at=last.undo_at)
