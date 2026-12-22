"""Looking up what a tool call did, right after it worked (ADR 0041 §1): is the email in Sent, is the
file there. The tool's own `confirm` (plugin SDK) reads it back; no model is involved.

It never changes how the call ended and never makes it run again: the call is already saved when this
starts, it gets a few seconds, it can only read, and whatever goes wrong here ends as "couldn't check".
What it found is saved with the call (`tool_executions.confirmation`):

    {"state": "confirmed" | "not_confirmed" | "unknown", "detail": "…", "link": "https://…" | null}
"""

import asyncio
import logging
import uuid
from collections.abc import Callable, Mapping
from contextlib import AbstractAsyncContextManager
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from botdesk_plugin_sdk import Confirmation, HttpClient, HttpResponse, NotDone, ToolContext
from botdesk_plugin_sdk.http import Params

from src.plugins.registry import RegisteredTool
from src.runtime.tool_access import ToolAccess
from src.services import tool_execution_service

if TYPE_CHECKING:
    from src.runtime.tool_pipeline import ExecuteDeps

logger = logging.getLogger(__name__)

CONFIRM_SECONDS = 5.0
DETAIL_CHARS = 300
LINK_CHARS = 2_000
TOO_SLOW = "It didn't answer in time."
NO_ANSWER = "BotDesk couldn't look it up."

_READS = frozenset({"GET", "HEAD", "OPTIONS"})


class ReadOnlyHttp:
    """`ctx.http` while a tool confirms itself: it may look, never change anything."""

    def __init__(self, http: HttpClient) -> None:
        self._http = http

    async def request(
        self,
        method: str,
        url: str,
        *,
        params: Params | None = None,
        json: Any = None,
        data: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> HttpResponse:
        if method.upper() not in _READS:
            raise NotDone("Confirming a call may only read.")
        return await self._http.request(method, url, params=params, json=json, data=data, headers=headers)


async def confirm_call(
    deps: "ExecuteDeps",
    tool: RegisteredTool,
    execution_id: uuid.UUID,
    tool_call_id: str,
    args: dict[str, Any],
    result: dict[str, Any],
    open_access: Callable[[], AbstractAsyncContextManager[ToolAccess]],
    *,
    seconds: float = CONFIRM_SECONDS,
) -> None:
    """Confirm a call that just worked and save what was found. Nothing for a tool that has no
    `confirm`. Raises only when the run itself is being cancelled."""
    if tool.spec.confirm is None:
        return
    try:
        async with asyncio.timeout(seconds), open_access() as access:
            context = ToolContext(
                org_id=deps.run.org_id,
                bot_id=deps.run.bot_id,
                run_id=deps.run.run_id,
                tool_call_id=tool_call_id,
                idempotency_key=f"{deps.run.run_id}:{tool_call_id}",
                logger=logging.getLogger(f"src.plugins.{tool.plugin_id}"),
                http=ReadOnlyHttp(access.http),
                connection=access.connection,
            )
            found = _saved(await tool.spec.confirm(tool.spec.args_model.model_validate(args), result, context))
    except TimeoutError:
        found = _unknown(TOO_SLOW)
    except Exception:
        logger.warning("Couldn't confirm %s in run %s", tool.name, deps.run.run_id, exc_info=True)
        found = _unknown(NO_ANSWER)
    try:
        async with deps.sessionmaker() as db:
            await tool_execution_service.save_confirmation(db, execution_id, found)
            await db.commit()
    except Exception:  # the work is done and saved: a receipt is never worth failing the run for
        logger.exception("Couldn't save what confirming %s found", tool.name)


def _saved(found: Confirmation) -> dict[str, Any]:
    if not isinstance(found, Confirmation):
        return _unknown(NO_ANSWER)
    state = "confirmed" if found.confirmed is True else "not_confirmed"
    return {"state": state, "detail": " ".join(str(found.detail).split())[:DETAIL_CHARS], "link": _link(found.link)}


def _unknown(detail: str) -> dict[str, Any]:
    return {"state": "unknown", "detail": detail, "link": None}


def _link(link: str | None) -> str | None:
    """Only a web address people can open: a plugin can't put a `javascript:` link in a receipt."""
    if not isinstance(link, str) or len(link) > LINK_CHARS:
        return None
    try:
        parts = urlsplit(link)
    except ValueError:
        return None
    return link if parts.scheme == "https" and parts.hostname else None
