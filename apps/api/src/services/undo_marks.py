"""What a receipt's row, and a line of "While you were away", say about Undo (ADR 0051): what a person can
still undo, and what somebody undid. Pure: from what is recorded about each tool call.

    "undo":   {"actionIds": [newest first, at most 100],
               "removes": [the files that would go away, because the bot made them]} | null    null: no button
    "undone": {"count", "by": {"id", "name"}, "at", "detail"} | null                  null: nobody tried

Both can be there: a line for a dozen actions can be undone in part. `count` 0 with a `detail`: nothing was
undone, because it changed since."""

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from botdesk_plugin_sdk import show_hidden

from src.core.database import as_utc
from src.plugins import files
from src.plugins.registry import RegisteredTool
from src.plugins.workshop import WORKSHOP_PLUGIN_ID

logger = logging.getLogger(__name__)

TOGETHER = 100  # one click undoes at most this many
PATH_CHARS = 300
SOMEONE = "Someone"  # their account is gone
SETTLED = ("undone", "kept")  # for good; "failed" may be tried again
UNDO_LATER_FIRST = "The bot changed this again after that. Undo that first."
# What Continue and Try again say then: the run's saved step still holds what was undone.
CANT_GO_ON = "Something this bot did was undone, so it can't just go on. Tell it what to do now."

Place = tuple[str, ...]  # something in an app, from the whole to the part (`ToolSpec.changed`)


@dataclass(frozen=True)
class Mark:
    """One tool call, as far as undoing it goes."""

    action_id: str
    can_undo: bool = False  # its tool knows how, it worked, its record has what that takes, and it isn't settled
    removes: tuple[str, ...] = ()  # the files undoing it takes away
    state: str | None = None  # `ToolExecution.undo_state`
    detail: str | None = None
    by_id: str | None = None
    by_name: str = SOMEONE
    at: datetime | None = None


def mark(row: Any, tool: RegisteredTool | None, *, worked: bool, by_name: str | None) -> Mark:
    """`row`: the tool call (or the same columns of it). `by_name`: the name of who undid it, None when
    their account is gone."""
    can_undo = worked and row.undo_state not in SETTLED and _can_be_undone(row, tool)
    keeps_files = tool is not None and tool.plugin_id in (files.FILES_PLUGIN_ID, WORKSHOP_PLUGIN_ID)
    made = files.made(row.result or {}) if can_undo and keeps_files else []
    return Mark(
        action_id=str(row.id),
        can_undo=can_undo,
        removes=tuple(plain_line(path, PATH_CHARS) for path in made),
        state=row.undo_state,
        detail=row.undo_detail,
        by_id=str(row.undo_by) if by_name is not None else None,
        by_name=plain_line(by_name, 80) if by_name else SOMEONE,
        at=row.undo_at,
    )


def has_undo(tool: RegisteredTool | None) -> bool:
    return tool is not None and tool.spec.undo is not None


def _can_be_undone(row: Any, tool: RegisteredTool | None) -> bool:
    """Whether the record has something to go by. Not when the call changed nothing, when what it changed was
    never noted (it's from before this) or couldn't be kept, or when the account it used is gone (a tool with
    `scopes` can't have worked without one)."""
    if tool is None or tool.spec.undo is None or (tool.spec.scopes and row.connection_id is None):
        return False
    return tool.spec.changed is None or bool(places(tool, row.result))


def places(tool: RegisteredTool | None, result: Mapping[str, Any] | None) -> Sequence[Place]:
    """What this call changed, as its tool names it. None for a tool that doesn't say."""
    if tool is None or tool.spec.changed is None:
        return ()
    try:
        return tool.spec.changed(dict(result or {}))
    except Exception:  # a result of an older version of the plugin
        logger.warning("%s couldn't say what it changed", tool.name, exc_info=True)
        return ()


def touch(these: Sequence[Place], those: Sequence[Place]) -> bool:
    """Whether one of these places is one of those, or around or inside it."""
    return any(all(mine == other for mine, other in zip(a, b, strict=False)) for a in these for b in those)


def shown(marks: Sequence[Mark]) -> dict[str, Any]:
    """The `undo` and `undone` of a line about these calls, given oldest first."""
    open_ = [mark for mark in reversed(marks) if mark.can_undo][:TOGETHER]
    offer = {
        "actionIds": [mark.action_id for mark in open_],
        "removes": list(dict.fromkeys(path for mark in open_ for path in mark.removes)),
    }
    return {"undo": offer if open_ else None, "undone": _undone(marks)}


def _undone(marks: Sequence[Mark]) -> dict[str, Any] | None:
    settled = [mark for mark in marks if mark.state in SETTLED and mark.at is not None]
    if not settled:
        return None
    last = max(settled, key=lambda mark: as_utc(mark.at) if mark.at else datetime.min)
    kept = sum(mark.state == "kept" for mark in settled)
    if len(marks) == 1:
        detail = last.detail
    elif kept:
        what = f"{kept} of {len(marks)} stay as they are" if kept < len(marks) else f"All {kept} stay as they are"
        detail = f"{what}: they changed since, or can't be put back any more."
    else:
        detail = None
    return {
        "count": len(settled) - kept,
        "by": {"id": last.by_id, "name": last.by_name},
        "at": as_utc(last.at).isoformat().replace("+00:00", "Z") if last.at else None,
        "detail": detail,
    }


def refreshed(receipt: Mapping[str, Any], marks: Mapping[str, Mark]) -> dict[str, Any]:
    """A saved receipt with its rows as they are now. A row that says nothing about undoing (what a checker
    found, a receipt from before this) stays as it is."""
    rows = []
    for row in receipt.get("rows") or []:
        known = [marks[action_id] for action_id in row.get("actionIds") or [] if action_id in marks]
        rows.append({**row, **shown(known)} if "undo" in row and known else row)
    return {**receipt, "rows": rows}


def plain_line(text: str, limit: int) -> str:
    """One line, cut to fit, with hidden and reversing characters shown: it may hold words from outside."""
    line = show_hidden(" ".join(text.split()))
    return line if len(line) <= limit else line[: limit - 1].rstrip() + "…"
