import uuid
from contextlib import suppress
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request, Response, status
from fastapi.responses import StreamingResponse

from src.api.bodies import pieces, read_body
from src.api.deps import AppSettings, ClientIp, CurrentUser, Db, Limiter, Runs
from src.controllers import desktop_controller
from src.core.errors import TooManyRequests
from src.core.rate_limit import Limit
from src.models import Desktop
from src.schemas.desktop import (
    AgentsReportIn,
    DesktopCreatedOut,
    DesktopIn,
    DesktopLinkIn,
    DesktopListOut,
    DesktopOut,
    DesktopRename,
    EventsIn,
    EventsOut,
    FileFetchIn,
    LinkCodeOut,
    LocalTurnOut,
    PermissionAnswer,
    PermissionAsk,
    PermissionWithdraw,
    ToolCallAnswer,
    ToolCallIn,
    TurnFinish,
    TurnToolsOut,
)
from src.services import desktop_service

# People's own computers (session cookie): a desktop belongs to a person, not an organization.
router = APIRouter(prefix="/desktops", tags=["desktops"])
# The desktop app's and the `botdesk` command's own door (ADR 0033, 0052): their desktop token, never a session.
desktop_router = APIRouter(prefix="/desktop", tags=["desktops"])

CALLS_PER_MINUTE = 600  # per desktop
TOO_MANY_CALLS = "This computer is calling too often. It tries again in a moment."


async def current_desktop(request: Request, db: Db) -> Desktop:
    """The desktop whose token is in `Authorization: Bearer`, seen just now (401 when it isn't linked: the
    app forgets the link). A session cookie doesn't count here. At most `CALLS_PER_MINUTE` calls a minute."""
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    desktop = await desktop_service.authenticate(db, token if scheme.lower() == "bearer" else None)
    await db.commit()  # `last_seen_at`, even when the call is then refused
    limiter = request.app.state.limiter
    if (wait := limiter.hit((f"desktop:{desktop.id}", Limit(CALLS_PER_MINUTE, 60)))) is not None:
        raise TooManyRequests(TOO_MANY_CALLS, retry_after_seconds=wait)
    return desktop


ThisDesktop = Annotated[Desktop, Depends(current_desktop)]
Wait = Annotated[int, Query(ge=0, le=25)]  # seconds a call may wait for something to happen


def _running_turns(running: Annotated[str | None, Query(max_length=1_000)] = None) -> set[uuid.UUID] | None:
    """`running=<id>,<id>` (or empty: none); no such parameter, from an app before ADR 0040, is None."""
    if running is None:
        return None
    ids = set()
    for turn_id in filter(None, running.split(",")):
        with suppress(ValueError):
            ids.add(uuid.UUID(turn_id))
    return ids


Running = Annotated[set[uuid.UUID] | None, Depends(_running_turns)]


@router.post("", status_code=status.HTTP_201_CREATED)
async def link_desktop(body: DesktopIn, user: CurrentUser, db: Db) -> DesktopCreatedOut:
    """Link this computer (from the desktop app's Settings → Local agents). Its token is in this answer only."""
    return await desktop_controller.link_desktop(db, user, body)


@router.post("/link-code", status_code=status.HTTP_201_CREATED)
async def new_link_code(user: CurrentUser, db: Db) -> LinkCodeOut:
    """A code to link a computer that's always on with (`botdesk link <code>` there, ADR 0052). It works once, for
    ten minutes, and ends the one you made before. The code is in this answer only."""
    return await desktop_controller.new_link_code(db, user)


@router.get("")
async def list_desktops(user: CurrentUser, db: Db) -> DesktopListOut:
    """Your linked computers, newest first."""
    return await desktop_controller.list_desktops(db, user)


@router.patch("/{desktop_id}")
async def rename_desktop(desktop_id: uuid.UUID, body: DesktopRename, user: CurrentUser, db: Db) -> DesktopOut:
    return await desktop_controller.rename_desktop(db, user, desktop_id, body)


@router.delete("/{desktop_id}", status_code=status.HTTP_204_NO_CONTENT)
async def unlink_desktop(desktop_id: uuid.UUID, user: CurrentUser, db: Db, runs: Runs) -> None:
    """Unlink it: its token stops working at once, the turn it works on fails and the ones waiting for it
    are cancelled."""
    await desktop_controller.unlink_desktop(db, runs, user, desktop_id)


@desktop_router.post("/link", status_code=status.HTTP_201_CREATED)
async def link_with_code(body: DesktopLinkIn, db: Db, limiter: Limiter, ip: ClientIp) -> DesktopCreatedOut:
    """The `botdesk` command links its computer with a code from Settings → Local agents. No session and no token:
    the code says whose computer it is. 400 for a wrong, a used and an expired code alike. The desktop's token is in
    this answer only."""
    return await desktop_controller.link_with_code(db, body, limiter=limiter, ip=ip)


@desktop_router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def unlink_this_desktop(desktop: ThisDesktop, db: Db, runs: Runs) -> None:
    """The computer unlinks itself (`botdesk unlink`): as when its owner does it on the website."""
    await desktop_controller.unlink_this_desktop(db, runs, desktop)


@desktop_router.get("")
async def this_desktop(desktop: ThisDesktop) -> DesktopOut:
    """The desktop this token links (the app checks its link with it)."""
    return desktop_controller.this_desktop(desktop)


@desktop_router.put("/agents")
async def report_agents(body: AgentsReportIn, desktop: ThisDesktop, db: Db) -> DesktopOut:
    """The local agents the app found: installed, signed in, and their models."""
    return await desktop_controller.report_agents(db, desktop, body)


@desktop_router.get("/turns/next", response_model=LocalTurnOut, responses={204: {"description": "Nothing to do"}})
async def next_turn(
    desktop: ThisDesktop, db: Db, runs: Runs, running: Running, wait: Wait = 0
) -> LocalTurnOut | Response:
    """Take the oldest turn for this computer (it's now working on it), or wait up to `wait` seconds for one:
    204 when none came. An app that can go on with a turn it had before (ADR 0040) says which turns it still
    runs an agent for: one that isn't among them, and that it had, is handed to it again."""
    turn = await desktop_controller.next_turn(db, runs, desktop, wait=wait, running=running)
    return turn if turn is not None else Response(status_code=status.HTTP_204_NO_CONTENT)


@desktop_router.post("/turns/{turn_id}/events")
async def add_events(turn_id: uuid.UUID, body: EventsIn, desktop: ThisDesktop, db: Db, runs: Runs) -> EventsOut:
    """What the agent did (words, steps, status); none is a heartbeat. `stop`: cancel the agent."""
    return await desktop_controller.add_events(db, runs, desktop, turn_id, body)


@desktop_router.post("/turns/{turn_id}/permissions")
async def ask_permission(
    turn_id: uuid.UUID, body: PermissionAsk, desktop: ThisDesktop, request: Request, db: Db, runs: Runs, wait: Wait = 0
) -> PermissionAnswer:
    """May the agent do this? BotDesk's policy answers, or a person: `pending` until they do (ask again)."""
    return await desktop_controller.ask_permission(
        db, runs, desktop, turn_id, body, wait=wait, hung_up=request.is_disconnected
    )


@desktop_router.post("/turns/{turn_id}/permissions/{request_id}/withdraw", status_code=status.HTTP_204_NO_CONTENT)
async def withdraw_permission(
    turn_id: uuid.UUID,
    request_id: Annotated[str, Path(min_length=1, max_length=120)],
    desktop: ThisDesktop,
    db: Db,
    runs: Runs,
    body: PermissionWithdraw | None = None,
) -> None:
    """The agent stopped waiting for this question: if nobody has answered it, it expires now. Safe to repeat."""
    await desktop_controller.withdraw_permission(
        db, runs, desktop, turn_id, request_id, body or PermissionWithdraw()
    )


@desktop_router.get("/turns/{turn_id}/tools")
async def turn_tools(turn_id: uuid.UUID, desktop: ThisDesktop, db: Db, runs: Runs) -> TurnToolsOut:
    """BotDesk's tools the turn's agent may use, as any bot's model gets them, and what to tell it about them."""
    return await desktop_controller.turn_tools(db, runs, desktop, turn_id)


@desktop_router.post("/turns/{turn_id}/tool-calls")
async def call_tool(
    turn_id: uuid.UUID, body: ToolCallIn, desktop: ThisDesktop, db: Db, runs: Runs, wait: Wait = 0
) -> ToolCallAnswer:
    """The agent calls one of BotDesk's tools: `done` with its answer, or `pending` while a person decides or
    it still runs (ask again with the same `callId`: it never runs twice)."""
    return await desktop_controller.call_tool(db, runs, desktop, turn_id, body, wait=wait)


@desktop_router.post("/turns/{turn_id}/files")
async def send_file(
    turn_id: uuid.UUID,
    call_id: Annotated[str, Query(alias="callId", min_length=1, max_length=100)],
    path: Annotated[str, Query(min_length=1, max_length=300)],
    desktop: ThisDesktop,
    request: Request,
    db: Db,
    runs: Runs,
    settings: AppSettings,
) -> ToolCallAnswer:
    """A file from the computer, as the request's body: it goes into the bot's Files and shows under its reply
    (ADR 0057). Answers as a tool call does; the same `callId` is the same call. 413 when it's too big."""
    data = await read_body(request, settings.file_max_mb * 1024 * 1024, "That file is too big for this BotDesk server.")
    return await desktop_controller.send_file(db, runs, desktop, turn_id, call_id=call_id, path=path, data=data)


@desktop_router.post(
    "/turns/{turn_id}/files/fetch",
    response_model=ToolCallAnswer,
    responses={200: {"content": {"application/octet-stream": {}}, "description": "The file, or why not (JSON)"}},
)
async def fetch_file(
    turn_id: uuid.UUID, body: FileFetchIn, desktop: ThisDesktop, db: Db, runs: Runs
) -> ToolCallAnswer | Response:
    """A file of the bot's, or a shared one, for the computer: always as `application/octet-stream`, whatever its
    type. JSON is the answer of a call that failed: there's no such file."""
    answer = await desktop_controller.fetch_file(db, runs, desktop, turn_id, body)
    if isinstance(answer, bytes):
        return StreamingResponse(pieces(answer), media_type="application/octet-stream")
    return answer


@desktop_router.post("/turns/{turn_id}/tool-calls/{call_id:path}/withdraw", status_code=status.HTTP_204_NO_CONTENT)
async def withdraw_call(
    turn_id: uuid.UUID,
    call_id: Annotated[str, Path(min_length=1, max_length=120)],
    desktop: ThisDesktop,
    db: Db,
    runs: Runs,
) -> None:
    """The agent stopped waiting for this call: if nobody has answered its approval, it expires now. Safe to
    repeat; a call that is running or done stays as it is."""
    await desktop_controller.withdraw_call(db, runs, desktop, turn_id, call_id)


@desktop_router.post("/turns/{turn_id}/finish", status_code=status.HTTP_204_NO_CONTENT)
async def finish_turn(turn_id: uuid.UUID, body: TurnFinish, desktop: ThisDesktop, db: Db, runs: Runs) -> None:
    """The agent is done (or failed, or was cancelled). Safe to call again."""
    await desktop_controller.finish_turn(db, runs, desktop, turn_id, body)
