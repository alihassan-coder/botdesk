"""What a run really did, from its tool records: the ground its answer is checked against (ADR 0041).

`actions_of` turns the run's saved tool calls into `Action`s with words for people; `worth_checking`
says whether a run is worth another AI's time."""

import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models import ToolExecution
from src.plugins.registry import RegisteredTool
from src.plugins.team import is_team_tool
from src.plugins.web import WEB_HELPERS
from src.runtime.checking.sources import ToolRecord
from src.runtime.policy import STAYS_INSIDE

LOCAL_PREFIX = "local."  # a local agent's own step, on its person's computer (ADR 0033)
ENDED = ("succeeded", "failed", "denied")
LABEL_CHARS = 160
SEVERAL_SOURCES = 2
# Tools that find sources rather than read one: a search and one page is one source.
_LOOKS_FOR = ("search", "list", "find")

ToolOf = Callable[[str], RegisteredTool | None]


@dataclass(frozen=True)
class Action:
    """One tool call the run made, and what looking it up found."""

    execution_id: str
    tool: str  # "gmail.send"
    risk: str
    status: str  # succeeded | failed | denied
    title: str  # what the tool does: "Send an email"
    label: str  # what this call did: "Email sent to sara@acme.dev"
    args: Mapping[str, Any] = field(default_factory=dict)
    result: Mapping[str, Any] = field(default_factory=dict)
    error: str | None = None
    # {"state": confirmed | not_confirmed | unknown, "detail", "link"}, or None when nobody looked.
    confirmation: Mapping[str, Any] | None = None
    can_confirm: bool = False  # its tool has a way to look
    outside_text: bool = False  # its answer is text from outside BotDesk

    @property
    def worked(self) -> bool:
        return self.status == "succeeded"

    @property
    def local(self) -> bool:
        return self.tool.startswith(LOCAL_PREFIX)

    @property
    def changed_something(self) -> bool:
        """It did something, rather than read something."""
        return self.worked and self.risk != "read"

    @property
    def acted_outside(self) -> bool:
        return self.worked and self.risk not in STAYS_INSIDE

    @property
    def is_a_source(self) -> bool:
        name = self.tool.rpartition(".")[2]
        return self.worked and self.risk == "read" and self.outside_text and not name.startswith(_LOOKS_FOR)

    def as_record(self) -> ToolRecord:
        # A file taints the run like outside text, but the bot may have written it itself: it proves nothing.
        outside = self.outside_text and not self.tool.startswith("files.")
        return ToolRecord(self.tool, self.risk, dict(self.args), dict(self.result), outside=outside)


async def actions_of(db: AsyncSession, run_id: uuid.UUID, tool_of: ToolOf) -> list[Action]:
    """The run's ended tool calls, oldest first. Handoffs aren't among them: their card shows them, and
    the teammate's own reply has its own receipt. What its helpers looked up is (ADR 0047), but not what they
    reported: only a page that was really read is a source."""
    rows = await db.scalars(
        select(ToolExecution)
        .where(ToolExecution.run_id == run_id, ToolExecution.status.in_(ENDED))
        .order_by(ToolExecution.created_at, ToolExecution.id)
    )
    return [
        action_of(row, tool_of(row.tool_name))
        for row in rows
        if not is_team_tool(row.tool_name) and row.tool_name != WEB_HELPERS
    ]


def action_of(row: ToolExecution, tool: RegisteredTool | None) -> Action:
    title, label = _words(row, tool)
    return Action(
        execution_id=str(row.id),
        tool=row.tool_name,
        risk=row.risk,
        status=row.status,
        title=title,
        label=label,
        args=row.args,
        result=row.result or {},
        error=row.error,
        confirmation=row.confirmation,
        can_confirm=tool is not None and tool.spec.confirm is not None,
        outside_text=tool.spec.untrusted_output if tool else row.tool_name.startswith(LOCAL_PREFIX),
    )


def _words(row: ToolExecution, tool: RegisteredTool | None) -> tuple[str, str]:
    if tool is None:  # a local agent's step, or a tool that's gone since
        title = str(row.args.get("title") or row.tool_name.rpartition(".")[2].replace("_", " ").capitalize())
        return _line(title), _line(title)
    try:
        label = tool.spec.done_summary(tool.spec.args_model.model_validate(row.args))
    except Exception:  # the arguments don't fit the tool any more, or a plugin's words failed
        label = tool.spec.title
    return tool.spec.title, _line(label) or tool.spec.title


def _line(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= LABEL_CHARS else text[: LABEL_CHARS - 1].rstrip() + "…"


def worth_checking(actions: Sequence[Action], *, unattended: bool) -> bool:
    """Whether another AI should look (ADR 0041 §2): the run acted outside BotDesk, made or changed a
    file, read several sources, or ran while nobody was watching (a routine, a trigger). Small talk, one
    look-up and changes inside BotDesk a person asked for aren't worth it."""
    return (
        unattended
        or any(action.acted_outside for action in actions)
        or any(action.worked and action.tool == "files.save" for action in actions)
        or len({(action.tool, str(sorted(action.args.items()))) for action in actions if action.is_a_source})
        >= SEVERAL_SOURCES
    )
