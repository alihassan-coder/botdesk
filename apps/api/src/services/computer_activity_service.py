"""What a bot did on its cloud computer (ADR 0020): its recent commands with their output, for the
Computer tab's terminal. Only from chats the viewer is in: someone else's private chat with the bot
stays private (the screen shows the computer as it is; the commands' history is per chat)."""

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models import Run, ThreadParticipant, ToolExecution
from src.schemas.computer import ComputerActivityItem, ComputerActivityOut

# The tools that run something on the computer, and the argument that says what.
COMMAND_TOOLS: dict[str, str] = {
    "computer.run": "command",
    "computer.inspect": "command",
    "computer.start_app": "command",
}
MAX_OUTPUT = 4_000
DEFAULT_LIMIT = 40


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _output(result: dict[str, Any] | None) -> str | None:
    text = _text((result or {}).get("output"))
    if text is None or len(text) <= MAX_OUTPUT:
        return text
    return "…" + text[-MAX_OUTPUT:]  # the end is what matters most: errors and the last lines


async def recent(
    db: AsyncSession, *, org_id: uuid.UUID, bot_id: uuid.UUID, user_id: uuid.UUID, limit: int = DEFAULT_LIMIT
) -> ComputerActivityOut:
    """The bot's last `limit` commands on its computer, oldest first, from chats `user_id` is in."""
    in_my_chats = select(ThreadParticipant.thread_id).where(
        ThreadParticipant.participant_type == "user", ThreadParticipant.participant_id == user_id
    )
    rows = (
        await db.execute(
            select(ToolExecution)
            .join(Run, Run.id == ToolExecution.run_id)
            .where(
                ToolExecution.org_id == org_id,
                Run.bot_id == bot_id,
                Run.thread_id.in_(in_my_chats),
                ToolExecution.tool_name.in_(COMMAND_TOOLS),
            )
            .order_by(ToolExecution.created_at.desc(), ToolExecution.id.desc())
            .limit(limit)
        )
    ).scalars()
    items = []
    for execution in rows:
        args = execution.args or {}
        result = execution.result or {}
        exit_code = result.get("exitCode")
        seconds = result.get("seconds")
        items.append(
            ComputerActivityItem(
                id=execution.id,
                tool=execution.tool_name,
                command=_text(args.get(COMMAND_TOOLS[execution.tool_name])) or "",
                cwd=_text(args.get("cwd")) or _text(result.get("cwd")),
                status=execution.status,
                exit_code=exit_code if isinstance(exit_code, int) else None,
                output=_output(execution.result),
                seconds=float(seconds) if isinstance(seconds, (int, float)) else None,
                error=execution.error,
                at=execution.created_at,
            )
        )
    return ComputerActivityOut(items=list(reversed(items)))
