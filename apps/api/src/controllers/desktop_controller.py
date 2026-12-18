"""Handles desktops (ADR 0033): people link, list, rename and unlink their own computers (session cookie), and
the desktop app reports its tools and works on local turns (its desktop token). The rules are in
`desktop_service` and `local_turn_service`; this layer commits, announces and resumes runs."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from src.models import Desktop, User
from src.schemas.desktop import AgentsReportIn, DesktopCreatedOut, DesktopIn, DesktopListOut, DesktopOut, DesktopRename
from src.services import desktop_service

# People


async def link_desktop(db: AsyncSession, user: User, body: DesktopIn) -> DesktopCreatedOut:
    desktop, token = await desktop_service.link(db, user.id, body)
    await db.commit()
    await db.refresh(desktop)
    return DesktopCreatedOut(desktop=desktop_service.desktop_out(desktop), token=token)


async def list_desktops(db: AsyncSession, user: User) -> DesktopListOut:
    desktops = await desktop_service.list_mine(db, user.id)
    return DesktopListOut(desktops=[desktop_service.desktop_out(desktop) for desktop in desktops])


async def rename_desktop(db: AsyncSession, user: User, desktop_id: uuid.UUID, body: DesktopRename) -> DesktopOut:
    desktop = await desktop_service.get_mine(db, user.id, desktop_id)
    desktop.name = body.name
    await db.commit()
    await db.refresh(desktop)
    return desktop_service.desktop_out(desktop)


async def unlink_desktop(db: AsyncSession, user: User, desktop_id: uuid.UUID) -> None:
    desktop = await desktop_service.get_mine(db, user.id, desktop_id)
    await desktop_service.remove(db, desktop)
    await db.commit()


# The desktop app


def this_desktop(desktop: Desktop) -> DesktopOut:
    return desktop_service.desktop_out(desktop)


async def report_agents(db: AsyncSession, desktop: Desktop, body: AgentsReportIn) -> DesktopOut:
    desktop_service.report_agents(desktop, body)
    await db.commit()
    await db.refresh(desktop)
    return desktop_service.desktop_out(desktop)
