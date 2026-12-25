"""The files a run made, as cards under its reply (ADR 0053): what someone asked for is there to open, not only
named in the text. From what is recorded about its tool calls, never from what the model says it made.

A file made with Make files, or brought from a computer, is always shown; one a bot saved as text, or downloaded from
a page, only when it wasn't there before, so what a bot keeps for itself doesn't come back under every reply."""

from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models import File, Run, ToolExecution
from src.plugins.files import FILES_SEND, written
from src.plugins.workshop import WORKSHOP_RUNS, WORKSHOP_WRITE
from src.services.thread_service import file_part

MOST_CARDS = 8
_ALWAYS = (WORKSHOP_WRITE, *WORKSHOP_RUNS, FILES_SEND, "computer.download")
_WHEN_NEW = ("files.save", "browser.download")


async def cards(db: AsyncSession, run: Run) -> list[dict[str, Any]]:
    """The `file` parts, in the order the files were made. One that's gone, or that a later run or a person saved
    over, or whose making was undone, isn't there."""
    calls = await db.execute(
        select(ToolExecution.tool_name, ToolExecution.result)
        .where(
            ToolExecution.run_id == run.id,
            ToolExecution.tool_name.in_((*_ALWAYS, *_WHEN_NEW)),
            ToolExecution.status == "succeeded",
            or_(ToolExecution.undo_state.is_(None), ToolExecution.undo_state != "undone"),
        )
        .order_by(ToolExecution.created_at, ToolExecution.id)
    )
    made: dict[tuple[bool, str], bool] = {}  # (shared, path): to be shown even if it was there before
    for tool, result in calls:
        for each in written(result or {}):
            if path := each.get("path"):
                place = (bool(each.get("shared")), str(path))
                made[place] = made.get(place, False) or tool in _ALWAYS
    if not made:
        return []
    rows = await db.scalars(
        select(File).where(
            File.org_id == run.org_id,
            File.run_id == run.id,
            File.path.in_({path for _, path in made}),
            or_(File.bot_id == run.bot_id, File.bot_id.is_(None)),
        )
    )
    files = {(file.bot_id is None, file.path): file for file in rows}
    shown = [
        files[place]
        for place, always in made.items()
        if place in files and (always or files[place].created_at >= run.created_at)
    ]
    return [file_part(file) for file in shown[:MOST_CARDS]]
