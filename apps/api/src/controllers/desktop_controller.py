"""Handles desktops (ADR 0033): people link, list, rename and unlink their own computers (session cookie), and
the desktop app reports its tools and works on local turns (its desktop token). The rules are in
`desktop_service` and `local_turn_service`; this layer commits, wakes whoever waits, and resumes the runs
a turn's end lets go on."""

import asyncio
import time
import uuid
from collections.abc import Awaitable, Callable, Collection
from contextlib import suppress

from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import utcnow
from src.core.rate_limit import RateLimiter
from src.models import Desktop, Run, User
from src.runtime.runner import RunManager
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
from src.services import auth_limits, desktop_service, local_tool_service, local_turn_service, local_turn_waits

RECHECK_SECONDS = 3.0  # a waiting call looks again this often, even when nothing woke it

# People


async def link_desktop(db: AsyncSession, user: User, body: DesktopIn) -> DesktopCreatedOut:
    desktop, token = await desktop_service.link(db, user.id, body)
    await db.commit()
    await db.refresh(desktop)
    return DesktopCreatedOut(desktop=desktop_service.desktop_out(desktop), token=token)


async def new_link_code(db: AsyncSession, user: User) -> LinkCodeOut:
    code, expires_at = await desktop_service.new_link_code(db, user.id)
    await db.commit()
    return LinkCodeOut(code=code, expires_at=expires_at)


async def list_desktops(db: AsyncSession, user: User) -> DesktopListOut:
    desktops = await desktop_service.list_mine(db, user.id)
    return DesktopListOut(desktops=[desktop_service.desktop_out(desktop) for desktop in desktops])


async def rename_desktop(db: AsyncSession, user: User, desktop_id: uuid.UUID, body: DesktopRename) -> DesktopOut:
    desktop = await desktop_service.get_mine(db, user.id, desktop_id)
    desktop.name = body.name
    await db.commit()
    await db.refresh(desktop)
    return desktop_service.desktop_out(desktop)


async def unlink_desktop(db: AsyncSession, runs: RunManager, user: User, desktop_id: uuid.UUID) -> None:
    """The desktop goes with its token; the turn it works on fails and those waiting for it are cancelled."""
    await unlink_this_desktop(db, runs, await desktop_service.get_mine(db, user.id, desktop_id))


# The desktop app, and the `botdesk` command


async def link_with_code(db: AsyncSession, body: DesktopLinkIn, *, limiter: RateLimiter, ip: str) -> DesktopCreatedOut:
    auth_limits.use_link_code(limiter, ip=ip)
    desktop, token = await desktop_service.link_with_code(db, body.code, body)
    await db.commit()
    await db.refresh(desktop)
    return DesktopCreatedOut(desktop=desktop_service.desktop_out(desktop), token=token)


async def unlink_this_desktop(db: AsyncSession, runs: RunManager, desktop: Desktop) -> None:
    resume = await local_turn_service.desktop_unlinked(db, desktop)
    await desktop_service.remove(db, desktop)
    await _resume_and_commit(db, runs, resume)


def this_desktop(desktop: Desktop) -> DesktopOut:
    return desktop_service.desktop_out(desktop)


async def report_agents(db: AsyncSession, desktop: Desktop, body: AgentsReportIn) -> DesktopOut:
    desktop_service.report_agents(desktop, body)
    await db.commit()
    await db.refresh(desktop)
    return desktop_service.desktop_out(desktop)


async def next_turn(
    db: AsyncSession, runs: RunManager, desktop: Desktop, *, wait: int, running: Collection[uuid.UUID] | None
) -> LocalTurnOut | None:
    """The oldest turn this desktop can work on, now taken; else wait up to `wait` seconds for one. `running`:
    the turns the app still runs an agent for (None: an app that doesn't say)."""
    await db.close()  # the wait can be long: borrow a connection only for each look
    asked_at = utcnow()

    async def look() -> LocalTurnOut | None:
        while True:
            async with runs.sessionmaker() as session:
                taken = await local_turn_waits.take_next(session, desktop.id, running=running, asked_at=asked_at)
                if taken is None:
                    return None
                out = await local_turn_service.turn_out(session, taken.turn, runs.settings) if taken.turn else None
                if taken.resume is not None:
                    await runs.resume(session, taken.resume)
                if taken.settle is not None:
                    await runs.settle_local_turn(session, taken.settle)
                thread_id = taken.thread_id
                await session.commit()
            runs.bus.announce(thread_id)
            if out is not None:
                return out

    return await _wait_for(runs, desktop.id, wait, look)


async def add_events(
    db: AsyncSession, runs: RunManager, desktop: Desktop, turn_id: uuid.UUID, body: EventsIn
) -> EventsOut:
    thread_id = await local_turn_service.thread_of(db, desktop.id, turn_id)
    heard = await local_turn_service.add_events(db, desktop.id, turn_id, body.events)
    if heard.parked:  # what it waits for may have come while its agent was being ended
        await runs.settle_local_turn(db, turn_id)
    await db.commit()
    runs.bus.announce(thread_id)
    return EventsOut(stop=heard.stop)


async def ask_permission(
    db: AsyncSession,
    runs: RunManager,
    desktop: Desktop,
    turn_id: uuid.UUID,
    body: PermissionAsk,
    *,
    wait: int,
    hung_up: Callable[[], Awaitable[bool]],
) -> PermissionAnswer:
    """The policy's answer, or the requester's once they decide: `pending` after `wait` seconds without one.
    Once the app has `hung_up` this stops looking: an answer that comes then would count as heard, and the agent
    that goes on has to get it when it asks again (ADR 0040)."""
    thread_id = await local_turn_service.thread_of(db, desktop.id, turn_id)
    answer = await local_turn_service.ask_permission(db, desktop.id, turn_id, body, runs.settings, tell=runs.tell)
    await db.commit()
    runs.bus.announce(thread_id)  # a new question is an approval people see now
    await db.close()  # the wait can be long: borrow a connection only for each look
    if answer.decision != "pending" or wait == 0:
        return answer

    async def look() -> PermissionAnswer | None:
        nonlocal answer
        if await hung_up():
            return answer
        async with runs.sessionmaker() as session:
            answer = await local_turn_service.ask_permission(
                session, desktop.id, turn_id, body, runs.settings, tell=runs.tell
            )
            await session.commit()
        return None if answer.decision == "pending" else answer

    return await _wait_for(runs, thread_id, wait, look) or answer


async def withdraw_permission(
    db: AsyncSession,
    runs: RunManager,
    desktop: Desktop,
    turn_id: uuid.UUID,
    request_id: str,
    withdraw: PermissionWithdraw,
) -> None:
    thread_id = await local_turn_service.thread_of(db, desktop.id, turn_id)
    await local_turn_service.withdraw_permission(
        db, desktop.id, turn_id, request_id, person_acted=withdraw.why == "person-acted"
    )
    await db.commit()
    runs.bus.announce(thread_id)  # the approval card ends for people looking at the chat


async def turn_tools(db: AsyncSession, runs: RunManager, desktop: Desktop, turn_id: uuid.UUID) -> TurnToolsOut:
    await db.close()
    return await local_tool_service.offer(local_tool_service.tool_deps(runs), desktop.id, turn_id)


async def call_tool(
    db: AsyncSession, runs: RunManager, desktop: Desktop, turn_id: uuid.UUID, body: ToolCallIn, *, wait: int
) -> ToolCallAnswer:
    """The tool's answer, or `pending` after `wait` seconds without one. Someone's decision (or another
    request finishing the call) wakes it; a tool that may run then runs here, however long it takes."""
    thread_id = await local_turn_service.thread_of(db, desktop.id, turn_id)
    await db.close()  # neither the wait nor the tool holds a connection
    deps = local_tool_service.tool_deps(runs)
    answer = ToolCallAnswer(status="pending")

    async def look() -> ToolCallAnswer | None:
        nonlocal answer
        answer = await local_tool_service.call(deps, desktop.id, turn_id, body)
        return answer if answer.status == "done" else None

    return await _wait_for(runs, thread_id, wait, look) or answer


async def send_file(
    db: AsyncSession, runs: RunManager, desktop: Desktop, turn_id: uuid.UUID, *, call_id: str, path: str, data: bytes
) -> ToolCallAnswer:
    await db.close()  # storing it can take a while
    deps = local_tool_service.tool_deps(runs)
    return await local_tool_service.send_file(deps, desktop.id, turn_id, call_id=call_id, path=path, data=data)


async def fetch_file(
    db: AsyncSession, runs: RunManager, desktop: Desktop, turn_id: uuid.UUID, body: FileFetchIn
) -> bytes | ToolCallAnswer:
    await db.close()
    return await local_tool_service.fetch_file(local_tool_service.tool_deps(runs), desktop.id, turn_id, body)


async def withdraw_call(db: AsyncSession, runs: RunManager, desktop: Desktop, turn_id: uuid.UUID, call_id: str) -> None:
    thread_id = await local_turn_service.thread_of(db, desktop.id, turn_id)
    await local_turn_service.withdraw_call(db, desktop.id, turn_id, call_id)
    await db.commit()
    runs.bus.announce(thread_id)  # the approval card ends for people looking at the chat


async def finish_turn(
    db: AsyncSession, runs: RunManager, desktop: Desktop, turn_id: uuid.UUID, body: TurnFinish
) -> None:
    thread_id = await local_turn_service.thread_of(db, desktop.id, turn_id)
    run = await local_turn_service.finish(db, desktop.id, turn_id, body)
    await _resume_and_commit(db, runs, [run] if run else [])
    runs.bus.announce(thread_id)


async def _resume_and_commit(db: AsyncSession, runs: RunManager, resume: list[Run]) -> None:
    for run in resume:
        await runs.resume(db, run)
    await db.commit()
    for run in resume:
        runs.bus.announce(run.thread_id)


async def _wait_for[T](
    runs: RunManager, key: uuid.UUID, wait: int, look: Callable[[], Awaitable[T | None]]
) -> T | None:
    """`look` until it finds something or `wait` seconds pass: again whenever `key` is announced on the
    event bus (fed by Postgres notifications from other processes), and every few seconds anyway."""
    deadline = time.monotonic() + wait
    with runs.bus.listen(key) as wake_up:
        while True:
            wake_up.clear()  # before looking, so a change made during the look still wakes us
            if (found := await look()) is not None:
                return found
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            with suppress(TimeoutError):
                await asyncio.wait_for(wake_up.wait(), min(RECHECK_SECONDS, left))
