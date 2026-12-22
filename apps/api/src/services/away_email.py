"""The away report as an email, the link that stops it, and the one that has to be opened before the first.

Both links carry the organization and the member, encrypted, each with a key of its own (SECRET_KEY, its own
purpose), so nothing is stored for them and nobody can make one for somebody else. All the first can do is
switch this email off. The second goes to an address nobody has proved is theirs yet, so it carries that
address too, works for `CONFIRM_DAYS`, and its email says nothing anyone typed.
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from src.core.config import Settings
from src.core.errors import NotFound
from src.core.secrets import SecretBox, SecretUnreadable, build_secret_box
from src.emails import Email
from src.emails.templates import AwayLine, AwaySection, away_email, confirm_daily_email
from src.schemas.away import AwayCounts, AwayItem
from src.services.away_service import Report
from src.services.email_service import EmailMessage

UNSUBSCRIBE_PURPOSE = b"botdesk:unsubscribe:v1"
BAD_LINK = "This link doesn't work. Sign in and switch the daily email off in Settings → Notifications."
CONFIRM_PURPOSE = b"botdesk:confirm-daily-email:v1"
CONFIRM_DAYS = 7
OLD_CONFIRM_LINK = (
    "This link doesn't work any more. Switch the daily email off and on again in Settings → Notifications, and "
    "we'll send you a new one."
)
SHOWN = 5  # lines of each group


def _box(settings: Settings, purpose: bytes = UNSUBSCRIBE_PURPOSE) -> SecretBox:
    return build_secret_box(settings, purpose=purpose)


def _sealed(box: SecretBox, text: str) -> str:
    # Without base64's "=" at the end, which mail apps and browsers may write as "%3D".
    return box.encrypt(text).rstrip("=")


def _opened(box: SecretBox, token: str) -> str:
    bare = token.rstrip("=")
    return box.decrypt(bare + "=" * (-len(bare) % 4))


def unsubscribe_token(settings: Settings, *, org_id: uuid.UUID, user_id: uuid.UUID) -> str:
    return _sealed(_box(settings), f"{org_id}:{user_id}")


def read_token(settings: Settings, token: str) -> tuple[uuid.UUID, uuid.UUID]:
    """(organization, member), or NotFound for a link that isn't one of ours."""
    try:
        org_id, user_id = _opened(_box(settings), token).split(":")
        return uuid.UUID(org_id), uuid.UUID(user_id)
    except (SecretUnreadable, ValueError) as error:
        raise NotFound(BAD_LINK) from error


@dataclass(frozen=True)
class Confirmation:
    org_id: uuid.UUID
    user_id: uuid.UUID
    address: str


def confirm_token(settings: Settings, asked: Confirmation, now: datetime) -> str:
    ends = int((now + timedelta(days=CONFIRM_DAYS)).timestamp())
    return _sealed(_box(settings, CONFIRM_PURPOSE), f"{asked.org_id}:{asked.user_id}:{ends}:{asked.address}")


def read_confirm_token(settings: Settings, token: str, now: datetime) -> Confirmation:
    """Whose link it is, or NotFound for one that isn't ours or is too old."""
    try:
        org_id, user_id, ends, address = _opened(_box(settings, CONFIRM_PURPOSE), token).split(":", 3)
        if now.timestamp() > int(ends):
            raise NotFound(OLD_CONFIRM_LINK)
        return Confirmation(uuid.UUID(org_id), uuid.UUID(user_id), address)
    except (SecretUnreadable, ValueError) as error:
        raise NotFound(OLD_CONFIRM_LINK) from error


def confirm_message(settings: Settings, asked: Confirmation, now: datetime) -> EmailMessage:
    url = f"{settings.web_app_url.rstrip('/')}/confirm-daily-email/{confirm_token(settings, asked, now)}"
    return EmailMessage.build(confirm_daily_email(url=url), to_email=asked.address, link=url)


def headline(counts: AwayCounts) -> str:
    """ "While you were away: 4 done, 1 needs you". The web's `awayHeadline` (lib/away.ts) says the same."""
    parts = [
        f"{counts.done} done" if counts.done else "",
        f"{counts.answered} answered" if counts.answered else "",
        f"{counts.failed} didn't work" if counts.failed else "",
        f"{counts.needs_you} {'needs' if counts.needs_you == 1 else 'need'} you" if counts.needs_you else "",
    ]
    return f"While you were away: {', '.join(part for part in parts if part)}"


@dataclass(frozen=True)
class AwayMail:
    """Everything the email needs besides the report itself."""

    org_id: uuid.UUID
    org_name: str
    user_id: uuid.UUID
    address: str
    name: str
    bot_names: Mapping[uuid.UUID, str]


def message(report: Report, to: AwayMail, settings: Settings) -> EmailMessage:
    token = unsubscribe_token(settings, org_id=to.org_id, user_id=to.user_id)
    url = f"{settings.web_app_url.rstrip('/')}/home?org={to.org_id}"  # they may be in several
    email = away_email(
        org_name=to.org_name,
        headline=headline(report.counts),
        sections=_sections(report, to.bot_names),
        url=url,
        # A page, not the API: it asks the API to stop with a POST, so a mail scanner that only opens
        # links doesn't switch the email off.
        unsubscribe_url=f"{settings.web_app_url.rstrip('/')}/unsubscribe/{token}",
    )
    return _built(email, to, url, f"{settings.api_public_url.rstrip('/')}/api/v1/away/unsubscribe/{token}")


def _built(email: Email, to: AwayMail, url: str, one_click: str) -> EmailMessage:
    # The mail app's own "Unsubscribe" button (RFC 8058): it POSTs to this address.
    headers = {"List-Unsubscribe": f"<{one_click}>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"}
    return EmailMessage.build(email, to_email=to.address, to_name=to.name, link=url, headers=headers)


def _sections(report: Report, names: Mapping[uuid.UUID, str]) -> list[AwaySection]:
    def who(bot_id: uuid.UUID | None) -> str:
        return names.get(bot_id, "A bot") if bot_id else "A bot"

    needs = [AwayLine(view.approval.title, who(view.approval.bot_id)) for view in report.approvals]
    needs += [AwayLine(f"{who(check.bot_id)} needs a person to check", check.reason) for check in report.checks]
    upcoming = [
        AwayLine(f"{next_.at.astimezone(ZoneInfo(next_.timezone)):%H:%M} {next_.name}", who(next_.bot_id))
        for next_ in report.next_up
    ]
    counts = report.counts

    def lines(items: list[AwayItem]) -> list[AwayLine]:
        return [AwayLine(item.title, _said(item, who(item.bot_id))) for item in items]

    groups = [
        ("Needs you", needs, len(needs)),
        ("Done", lines([item for item in report.done if item.outcome == "done"]), counts.done),
        ("Didn't work", lines(report.failed), counts.failed),
        ("Answered", lines([item for item in report.done if item.outcome == "answered"]), counts.answered),
        ("Next up today", upcoming, len(upcoming)),
    ]
    return [(title, lines[:SHOWN], max(0, total - SHOWN)) for title, lines, total in groups if lines]


def _said(item: AwayItem, bot: str) -> str:
    """Why it failed, what didn't happen, and what was really done: also before it failed, or they'd ask for
    it again and it would happen twice."""
    did = ". ".join(action.text for action in item.actions if not action.looked)
    if did and item.outcome == "failed":
        did = f"Before that: {did}"
    parts = [part for part in (item.reason, *item.problems, did) if part]
    ended = [part if part.endswith((".", "!", "?", "…")) else f"{part}." for part in parts[:-1]]
    return f"{bot}: {' '.join(ended + parts[-1:])}" if parts else bot
