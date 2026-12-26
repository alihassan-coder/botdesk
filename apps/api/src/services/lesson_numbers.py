"""Whether it helps (ADR 0062): how often people had to correct a bot in its first month, and in this one.

An action is a call that does something outside BotDesk: one it made, or one a person decided. Corrected: they changed
it, said no, or undid it. All of it is counted from the record, each time. There's no score, and a month with few
actions says nothing, so it isn't shown. A local agent's own steps on somebody's computer aren't counted: there are
too many small ones."""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import ColumnElement, Select, and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import as_utc
from src.models import Approval, Run, ToolExecution
from src.runtime.checking.record import LOCAL_PREFIX
from src.runtime.policy import STAYS_INSIDE

MONTH = timedelta(days=30)
ENOUGH = 10  # actions in a month, for its number to mean something


@dataclass(frozen=True)
class Period:
    since: datetime
    until: datetime
    actions: int
    corrected: int


async def months(db: AsyncSession, bot_id: uuid.UUID, now: datetime) -> tuple[Period | None, Period | None]:
    """The bot's first 30 days and its last 30. A bot younger than two months has only the last."""
    first = await db.scalar(_actions(bot_id).with_only_columns(func.min(ToolExecution.created_at)))
    if first is None:
        return None, None
    began, lately = as_utc(first), now - MONTH
    before = await _period(db, bot_id, began, began + MONTH) if began + MONTH <= lately else None
    return before, await _period(db, bot_id, lately, now)


async def _period(db: AsyncSession, bot_id: uuid.UUID, since: datetime, until: datetime) -> Period | None:
    counted = _actions(bot_id).with_only_columns(func.count(), func.sum(case((_corrected(), 1), else_=0)))
    row = (await db.execute(counted.where(ToolExecution.created_at >= since, ToolExecution.created_at < until))).one()
    return Period(since, until, row[0], int(row[1] or 0)) if row[0] >= ENOUGH else None


def _actions(bot_id: uuid.UUID) -> Select[ToolExecution]:
    decided = and_(Approval.status.in_(("approved", "edited", "denied")), Approval.decided_by.is_not(None))
    return (
        select(ToolExecution)
        .join(Run, Run.id == ToolExecution.run_id)
        .outerjoin(Approval, Approval.tool_execution_id == ToolExecution.id)
        .where(
            Run.bot_id == bot_id,
            ToolExecution.risk.not_in(STAYS_INSIDE),
            ToolExecution.tool_name.not_like(f"{LOCAL_PREFIX}%"),
            or_(ToolExecution.status == "succeeded", decided),
        )
    )


def _corrected() -> ColumnElement[bool]:
    said_no = and_(Approval.status == "denied", Approval.decided_by.is_not(None))
    undone = and_(ToolExecution.undo_state == "undone", ToolExecution.undo_by.is_not(None))
    return func.coalesce(or_(Approval.status == "edited", said_no), False) | func.coalesce(undone, False)
