"""Running a tool's own `undo` (ADR 0051), with the same small context as its `confirm`, but allowed to write.

It goes through the connection the action used and no other, for a few seconds, and never to a model. Whatever
goes wrong is said in one plain sentence; what an app answered may be in it, so nothing in it is hidden."""

import asyncio
import logging
from typing import Literal

from botdesk_plugin_sdk import NotConnected, ToolContext, ToolError, UndoResult
from pydantic import ValidationError

from src.models import Run, ToolExecution
from src.plugins.registry import ToolRegistry
from src.runtime.tool_access import ToolAccessProvider
from src.services.tool_execution_service import RunRef
from src.services.undo_marks import plain_line

logger = logging.getLogger(__name__)

SECONDS = 15.0  # for one
DETAIL_CHARS = 300

TOO_SLOW = "It didn't answer in time. Try again in a moment."
DIDNT_WORK = "BotDesk couldn't undo this just now. Try again in a moment."
NO_ACCOUNT = "The account this used isn't connected any more, so BotDesk can't undo it."
TOOL_CHANGED = "This tool has changed since, so BotDesk can't undo this any more."

Came = tuple[Literal["undone", "kept", "failed"], str | None]


async def undo_call(
    call: ToolExecution, run: Run, *, registry: ToolRegistry, access: ToolAccessProvider, seconds: float = SECONDS
) -> Came:
    """What came of it, and one sentence. `kept`: for good; `failed`: it may be tried again."""
    tool = registry.get(call.tool_name)
    if tool is None or tool.spec.undo is None:
        return "kept", TOOL_CHANGED
    try:
        args = tool.spec.args_model.model_validate(call.args)
    except ValidationError:
        return "kept", TOOL_CHANGED
    ref = RunRef(run_id=run.id, org_id=run.org_id, thread_id=run.thread_id, bot_id=run.bot_id)
    try:
        async with (
            asyncio.timeout(seconds),
            access.open(
                ref, tool, call.tool_call_id, connection_id=call.connection_id, timeout_seconds=seconds
            ) as opened,
        ):
            context = ToolContext(
                org_id=run.org_id,
                bot_id=run.bot_id,
                run_id=run.id,
                tool_call_id=call.tool_call_id,
                idempotency_key=f"{run.id}:{call.tool_call_id}:undo",
                logger=logging.getLogger(f"src.plugins.{tool.plugin_id}"),
                http=opened.http,
                connection=opened.connection,
            )
            return _came(await tool.spec.undo(args, call.result or {}, context))
    except TimeoutError:
        return "failed", TOO_SLOW
    except NotConnected as error:
        if call.connection_id is None:  # removed since: it's never done through another account of theirs
            return "kept", NO_ACCOUNT
        return "failed", plain_line(str(error), DETAIL_CHARS) or DIDNT_WORK
    except ToolError as error:
        return "failed", plain_line(str(error), DETAIL_CHARS) or DIDNT_WORK
    except Exception:
        logger.warning("Couldn't undo %s of run %s", tool.name, run.id, exc_info=True)
        return "failed", DIDNT_WORK


def _came(result: UndoResult) -> Came:
    return "undone" if result.undone else "kept", plain_line(result.detail, DETAIL_CHARS) or None
