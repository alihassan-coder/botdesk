"""Whether it helps (ADR 0062): how often people had to correct a bot in its first month, and in this one.

An action is one a person was asked about and answered, one they undid, or one that surely changed something they could
have corrected: outside BotDesk, or inside it when it can be undone, as a saved file can. Corrected: they changed it,
said no, or undid it. All of it is counted from the record, each time. There's no score, and a month with few actions
says nothing, so it isn't shown.

The number may look worse than it is, never better. So what counts when it's corrected counts when it isn't: else a
bot that saves as many wrong files as before, and now sends emails too, would seem to get better. And what nobody was
asked about and may only have read something is left out: a page opened after the run read outside text
is on record as sending something out (ADR 0004 §5), and an MCP tool nobody has looked at counts as that too (ADR 0012
§5). Nor do a local agent's own small steps on somebody's computer count, unless a person decided them."""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import ColumnElement, Select, String, and_, case, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import as_utc
from src.models import Approval, Run, ToolExecution
from src.plugins.registry import ToolRegistry
from src.runtime.checking.record import LOCAL_PREFIX
from src.runtime.policy import STAYS_INSIDE
from src.services.undo_marks import has_undo

MONTH = timedelta(days=30)
ENOUGH = 10  # actions in a month, for its number to mean something


@dataclass(frozen=True)
class Period:
    since: datetime
    until: datetime
    actions: int
    corrected: int


async def months(
    db: AsyncSession, bot_id: uuid.UUID, now: datetime, registry: ToolRegistry
) -> tuple[Period | None, Period | None]:
    """The bot's first 30 days and its last 30. A bot younger than two months has only the last."""
    actions = _actions(bot_id, registry)
    first = await db.scalar(actions.with_only_columns(func.min(ToolExecution.created_at)))
    if first is None:
        return None, None
    began, lately = as_utc(first), now - MONTH
    before = await _period(db, actions, began, began + MONTH) if began + MONTH <= lately else None
    return before, await _period(db, actions, lately, now)


async def _period(db: AsyncSession, actions: Select[ToolExecution], since: datetime, until: datetime) -> Period | None:
    counted = actions.with_only_columns(func.count(), func.sum(case((_corrected(), 1), else_=0)))
    row = (await db.execute(counted.where(ToolExecution.created_at >= since, ToolExecution.created_at < until))).one()
    return Period(since, until, row[0], int(row[1] or 0)) if row[0] >= ENOUGH else None


def _actions(bot_id: uuid.UUID, registry: ToolRegistry) -> Select[ToolExecution]:
    decided = and_(Approval.status.in_(("approved", "edited", "denied")), Approval.decided_by.is_not(None))
    return (
        select(ToolExecution)
        .join(Run, Run.id == ToolExecution.run_id)
        .outerjoin(Approval, Approval.tool_execution_id == ToolExecution.id)
        .where(
            Run.bot_id == bot_id,
            or_(func.coalesce(decided, False), _undone(), _changed_something(registry)),
        )
    )


def _changed_something(registry: ToolRegistry) -> ColumnElement[bool]:
    """And could have been corrected, by what the tool itself says it does. One BotDesk doesn't know counts by the
    record, unless that says "sent something out", which may stand for a tool that only reads."""
    tools = registry.tools()
    changing = [tool.name for tool in tools if tool.spec.risk not in STAYS_INSIDE or has_undo(tool)]
    unknown = and_(
        ToolExecution.tool_name.not_in([tool.name for tool in tools]),
        ToolExecution.tool_name.not_like(f"{LOCAL_PREFIX}%"),
        ToolExecution.risk.not_in([*STAYS_INSIDE, "external-send"]),
    )
    worked = and_(  # as `really_succeeded` has it
        ToolExecution.status == "succeeded",
        _answered("isError", missing="false").not_in(("true", "1")),
        _answered("exitCode", missing="0") == "0",
    )
    return and_(worked, or_(ToolExecution.tool_name.in_(changing), unknown))


def _answered(key: str, *, missing: str) -> ColumnElement[str]:
    """As text: an app answers what it likes, and one odd answer mustn't break the count."""
    return func.coalesce(cast(ToolExecution.result[key].as_string(), String), missing)


def _corrected() -> ColumnElement[bool]:
    said_no = and_(Approval.status == "denied", Approval.decided_by.is_not(None))
    return func.coalesce(or_(Approval.status == "edited", said_no), False) | _undone()


def _undone() -> ColumnElement[bool]:
    return func.coalesce(and_(ToolExecution.undo_state == "undone", ToolExecution.undo_by.is_not(None)), False)
