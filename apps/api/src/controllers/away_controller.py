"""Handles the away report: reading it, saying it was seen, and its daily email."""

from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import Access
from src.core.config import Settings
from src.core.database import utcnow
from src.core.errors import Conflict
from src.models import Membership
from src.runtime.runner import RunManager
from src.schemas.away import AwayReportOut, DailyEmailOut, SeenIn
from src.services import approval_service, away_email, away_service, mcp_server_service

NO_EMAIL_HERE = "This server can't send email yet. Whoever runs it can set that up."


async def report(db: AsyncSession, access: Access, runs: RunManager, settings: Settings) -> AwayReportOut:
    now = utcnow()
    member = await away_service.membership(db, org_id=access.org.id, user_id=access.user.id)
    window = away_service.window(member, now)
    registry = await mcp_server_service.org_registry(db, runs.registry, access.org.id, runs.mcp)
    found = await away_service.report(
        db,
        org_id=access.org.id,
        user_id=access.user.id,
        since=window.since,
        first_visit=window.first_visit,
        now=now,
        registry=registry,
    )
    return AwayReportOut(
        since=found.since,
        until=found.until,
        first_visit=found.first_visit,
        more=found.more,
        counts=found.counts,
        done=found.done,
        failed=found.failed,
        approvals=[approval_service.approval_out(view, registry) for view in found.approvals],
        checks=found.checks,
        next_up=found.next_up,
        daily_email=_daily_email(member, settings),
    )


async def seen(db: AsyncSession, access: Access, body: SeenIn) -> None:
    member = await away_service.membership(db, org_id=access.org.id, user_id=access.user.id, lock=True)
    away_service.mark_seen(member, until=body.until, done=body.done, now=utcnow())
    await db.commit()


async def daily_email(db: AsyncSession, access: Access, settings: Settings) -> DailyEmailOut:
    return _daily_email(await away_service.membership(db, org_id=access.org.id, user_id=access.user.id), settings)


async def set_daily_email(db: AsyncSession, access: Access, minute: int | None, settings: Settings) -> DailyEmailOut:
    if minute is not None and not settings.sends_real_email:
        raise Conflict(NO_EMAIL_HERE)
    member = await away_service.membership(db, org_id=access.org.id, user_id=access.user.id, lock=True)
    away_service.set_daily_email(member, minute, utcnow())
    await db.commit()
    return _daily_email(member, settings)


async def unsubscribe(db: AsyncSession, token: str, settings: Settings) -> None:
    org_id, user_id = away_email.read_token(settings, token)
    await away_service.stop_email(db, org_id=org_id, user_id=user_id)
    await db.commit()


def _daily_email(member: Membership, settings: Settings) -> DailyEmailOut:
    return DailyEmailOut(available=settings.sends_real_email, minute=member.daily_email_minute)
