"""Handles the away report: reading it, saying it was seen, and its daily email."""

from fastapi import BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import Access
from src.core.config import Settings
from src.core.database import utcnow
from src.core.errors import Conflict, NotFound
from src.core.rate_limit import RateLimiter
from src.models import Membership, User
from src.runtime.runner import RunManager
from src.schemas.away import AwayReportOut, DailyEmailOut, SeenIn
from src.services import approval_service, auth_limits, away_email, away_service, email_service, mcp_server_service
from src.services.away_email import Confirmation
from src.services.email_service import EmailSender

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
        failed_since=window.failed_since,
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
        daily_email=_daily_email(member, access.user, settings),
    )


async def seen(db: AsyncSession, access: Access, body: SeenIn) -> None:
    member = await away_service.membership(db, org_id=access.org.id, user_id=access.user.id, lock=True)
    away_service.mark_seen(member, until=body.until, done=body.done, now=utcnow())
    await db.commit()


async def daily_email(db: AsyncSession, access: Access, settings: Settings) -> DailyEmailOut:
    member = await away_service.membership(db, org_id=access.org.id, user_id=access.user.id)
    return _daily_email(member, access.user, settings)


async def set_daily_email(
    db: AsyncSession,
    access: Access,
    minute: int | None,
    settings: Settings,
    *,
    emails: EmailSender,
    background: BackgroundTasks,
    limiter: RateLimiter,
) -> DailyEmailOut:
    """Switched on for an address they haven't confirmed, a link goes there first (anyone can sign up with
    somebody else's address)."""
    if minute is not None and not settings.sends_real_email:
        raise Conflict(NO_EMAIL_HERE)
    member = await away_service.membership(db, org_id=access.org.id, user_id=access.user.id, lock=True)
    now, address = utcnow(), access.user.email
    switched_on = minute is not None and member.daily_email_minute is None
    ask = switched_on and member.daily_email_address != address
    if ask:
        auth_limits.confirm_daily_email(limiter, email=address)
    away_service.set_daily_email(member, minute, now)
    await db.commit()
    if ask:
        asked = Confirmation(org_id=access.org.id, user_id=access.user.id, address=address)
        message = away_email.confirm_message(settings, asked, now)
        background.add_task(email_service.send_quietly, emails, message)
    return _daily_email(member, access.user, settings)


async def confirm_email(db: AsyncSession, token: str, settings: Settings) -> None:
    asked = away_email.read_confirm_token(settings, token, utcnow())
    if not await away_service.confirm_email(db, org_id=asked.org_id, user_id=asked.user_id, address=asked.address):
        raise NotFound(away_email.OLD_CONFIRM_LINK)
    await db.commit()


async def unsubscribe(db: AsyncSession, token: str, settings: Settings) -> None:
    org_id, user_id = away_email.read_token(settings, token)
    await away_service.stop_email(db, org_id=org_id, user_id=user_id)
    await db.commit()


def _daily_email(member: Membership, user: User, settings: Settings) -> DailyEmailOut:
    return DailyEmailOut(
        available=settings.sends_real_email,
        minute=member.daily_email_minute,
        confirmed=member.daily_email_address == user.email,
    )
