"""What a run really did, from its tool records: the ground its answer is checked against (ADR 0041).

`actions_of` turns the run's saved tool calls into `Action`s with words for people; `worth_checking`
says whether a run is worth another AI's time."""

import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models import ToolExecution, User
from src.models.run import really_succeeded
from src.plugins.files import FILES_SEND
from src.plugins.registry import RegisteredTool
from src.plugins.team import is_team_tool
from src.plugins.web import WEB_HELPERS
from src.plugins.workshop import WORKSHOP_RUNS, WORKSHOP_WRITE
from src.runtime.checking.sources import ToolRecord
from src.runtime.policy import STAYS_INSIDE
from src.services import undo_marks
from src.services.undo_marks import Mark

LOCAL_PREFIX = "local."  # a local agent's own step, on its person's computer (ADR 0033)
ENDED = ("succeeded", "failed", "denied", "unknown")
# Nobody knows how these ended: no answer came back yet, or a local agent's turn ended without one.
LOST = ("started", "unknown")
# How a call ended, in truth. unknown: it may or may not have happened (its answer was lost on the way).
Outcome = Literal["done", "failed", "denied", "unknown"]
LABEL_CHARS = 160
SEVERAL_SOURCES = 2
# Tools that find sources rather than read one: a search and one page is one source.
_LOOKS_FOR = ("search", "list", "find")
# A file somebody may send on, so it's worth a second look.
_WRITES_FILES = frozenset({"files.save", "files.edit", FILES_SEND, WORKSHOP_WRITE, *WORKSHOP_RUNS})

ToolOf = Callable[[str], RegisteredTool | None]


@dataclass(frozen=True)
class Action:
    """One tool call the run made, and what looking it up found."""

    execution_id: str
    tool: str  # "gmail.send"
    risk: str
    status: str  # succeeded | failed | denied | started | unknown
    title: str  # what the tool does: "Send an email"
    label: str  # what this call did: "Email sent to sara@acme.dev"
    asked: str = ""  # what it was to do: "Send an email to sara@acme.dev"
    args: Mapping[str, Any] = field(default_factory=dict)
    result: Mapping[str, Any] = field(default_factory=dict)
    error: str | None = None
    # {"state": confirmed | not_confirmed | unknown, "detail", "link"}, or None when nobody looked.
    confirmation: Mapping[str, Any] | None = None
    can_confirm: bool = False  # its tool has a way to look
    outside_text: bool = False  # its answer is text from outside BotDesk
    valid: bool = True  # False: the call was put together wrong, so nothing was ever tried
    mark: Mark | None = None  # whether a person can undo it, or has (ADR 0051)

    @property
    def worked(self) -> bool:
        """It did what it was asked: a tool can also answer that it failed."""
        return really_succeeded(self.status, self.result)

    @property
    def outcome(self) -> Outcome:
        if self.status in LOST:
            return "unknown"
        if self.status == "denied":
            return "denied"
        # A command that ended in an error did run; its row says how it ended.
        return "failed" if self.status == "failed" or self.result.get("isError") else "done"

    @property
    def exit_code(self) -> int:
        """What a command ended with; not 0: an error."""
        return int(self.result.get("exitCode") or 0)

    @property
    def local(self) -> bool:
        return self.tool.startswith(LOCAL_PREFIX)

    @property
    def changed_something(self) -> bool:
        """It did something, rather than read something (and may have ended in an error after that)."""
        return self.outcome == "done" and self.risk != "read"

    @property
    def came_to_nothing(self) -> bool:
        """It was to change something, and didn't, or nobody knows: said as plainly as what was done. (Not a
        call that was put together wrong: nothing was ever tried.)"""
        return self.valid and self.risk != "read" and self.outcome != "done"

    @property
    def tried_outside(self) -> bool:
        """It acted outside BotDesk, or was to and failed: the answer may say it worked."""
        return self.valid and self.risk not in STAYS_INSIDE and self.outcome != "denied"

    @property
    def is_a_source(self) -> bool:
        name = self.tool.rpartition(".")[2]
        return self.worked and self.risk == "read" and self.outside_text and not name.startswith(_LOOKS_FOR)

    def as_record(self) -> ToolRecord:
        # A file taints the run like outside text, but the bot may have written it itself: it proves nothing.
        outside = self.outside_text and not self.tool.startswith("files.")
        return ToolRecord(self.tool, self.risk, dict(self.args), dict(self.result), outside=outside)


async def actions_of(db: AsyncSession, run_id: uuid.UUID, tool_of: ToolOf) -> list[Action]:
    """The run's tool calls that ended, and those nobody knows the end of, oldest first. (A local agent's own
    step that never said it ended isn't one of those: it only wasn't reported.) Handoffs aren't among them:
    their card shows them, and the teammate's own reply has its own receipt. What its helpers looked up is
    (ADR 0047), but not what they reported: only a page that was really read is a source."""
    lost = and_(ToolExecution.status == "started", ToolExecution.tool_name.not_like(f"{LOCAL_PREFIX}%"))
    rows = await db.execute(
        select(ToolExecution, User.name)
        .outerjoin(User, User.id == ToolExecution.undo_by)
        .where(ToolExecution.run_id == run_id, or_(ToolExecution.status.in_(ENDED), lost))
        .order_by(ToolExecution.created_at, ToolExecution.id)
    )
    return [
        action_of(row, tool_of(row.tool_name), undone_by=undone_by)
        for row, undone_by in rows
        if not is_team_tool(row.tool_name) and row.tool_name != WEB_HELPERS
    ]


def action_of(row: ToolExecution, tool: RegisteredTool | None, *, undone_by: str | None = None) -> Action:
    title, label, asked = _words(row, tool)
    return Action(
        execution_id=str(row.id),
        tool=row.tool_name,
        risk=row.risk,
        status=row.status,
        title=title,
        label=label,
        asked=asked,
        args=row.args,
        result=row.result or {},
        error=row.error,
        confirmation=row.confirmation,
        can_confirm=tool is not None and tool.spec.confirm is not None,
        outside_text=tool.spec.untrusted_output if tool else row.tool_name.startswith(LOCAL_PREFIX),
        valid=row.decision != "invalid",
        mark=undo_marks.mark(row, tool, worked=really_succeeded(row.status, row.result), by_name=undone_by),
    )


def _words(row: ToolExecution, tool: RegisteredTool | None) -> tuple[str, str, str]:
    """What the tool does, what this call did, and what it was to do."""
    if tool is None:  # a local agent's step, or a tool that's gone since
        title = str(row.args.get("title") or row.tool_name.rpartition(".")[2].replace("_", " ").capitalize())
        return _line(title), _line(title), _line(title)
    title = tool.spec.title
    try:
        args = tool.spec.args_model.model_validate(row.args)
        label, asked = tool.spec.done_summary(args), tool.spec.summary(args)
    except Exception:  # the arguments don't fit the tool any more, or a plugin's words failed
        label = asked = title
    return title, _line(label) or title, _line(asked) or title


def _line(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= LABEL_CHARS else text[: LABEL_CHARS - 1].rstrip() + "…"


def worth_checking(actions: Sequence[Action], *, unattended: bool) -> bool:
    """Whether another AI should look (ADR 0041 §2): the run acted outside BotDesk or failed to (the answer
    may say it did), made or changed a file, read several sources, or ran while nobody was watching (a
    routine, a trigger). Small talk, one look-up and changes inside BotDesk a person asked for aren't worth it."""
    return (
        unattended
        or any(action.tried_outside for action in actions)
        or any(action.worked and action.tool in _WRITES_FILES for action in actions)
        or len({(action.tool, str(sorted(action.args.items()))) for action in actions if action.is_a_source})
        >= SEVERAL_SOURCES
    )
