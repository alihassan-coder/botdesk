"""The away report as an email, and the link that stops it.

The link carries the organization and the member, encrypted with a key of its own (SECRET_KEY, its own
purpose), so nothing is stored for it and nobody can make one for somebody else. All it can do is
switch this email off.
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from src.core.config import Settings
from src.core.errors import NotFound
from src.core.secrets import SecretBox, SecretUnreadable, build_secret_box
from src.emails import Email
from src.emails.templates import AwayLine, AwaySection, away_email
from src.schemas.away import AwayCounts, AwayItem
from src.services.away_service import Report
from src.services.email_service import EmailMessage

UNSUBSCRIBE_PURPOSE = b"botdesk:unsubscribe:v1"
BAD_LINK = "This link doesn't work. Sign in and switch the daily email off in Settings → Notifications."
SHOWN = 5  # lines of each group


def _box(settings: Settings) -> SecretBox:
    return build_secret_box(settings, purpose=UNSUBSCRIBE_PURPOSE)


def unsubscribe_token(settings: Settings, *, org_id: uuid.UUID, user_id: uuid.UUID) -> str:
    # Without base64's "=" at the end, which mail apps and browsers may write as "%3D".
    return _box(settings).encrypt(f"{org_id}:{user_id}").rstrip("=")


def read_token(settings: Settings, token: str) -> tuple[uuid.UUID, uuid.UUID]:
    """(organization, member), or NotFound for a link that isn't one of ours."""
    try:
        bare = token.rstrip("=")
        org_id, user_id = _box(settings).decrypt(bare + "=" * (-len(bare) % 4)).split(":")
        return uuid.UUID(org_id), uuid.UUID(user_id)
    except (SecretUnreadable, ValueError) as error:
        raise NotFound(BAD_LINK) from error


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
    user_id: uuid.UUID
    address: str
    name: str
    bot_names: Mapping[uuid.UUID, str]


def message(report: Report, to: AwayMail, settings: Settings) -> EmailMessage:
    token = unsubscribe_token(settings, org_id=to.org_id, user_id=to.user_id)
    url = f"{settings.web_app_url.rstrip('/')}/home"
    email = away_email(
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
    done = counts.done + counts.answered
    groups = [
        ("Needs you", needs, len(needs)),
        ("Done", [AwayLine(item.title, _did(item, who(item.bot_id))) for item in report.done], done),
        ("Didn't work", [AwayLine(item.title, _why(item, who(item.bot_id))) for item in report.failed], counts.failed),
        ("Next up today", upcoming, len(upcoming)),
    ]
    return [(title, lines[:SHOWN], max(0, total - SHOWN)) for title, lines, total in groups if lines]


def _did(item: AwayItem, bot: str) -> str:
    if item.outcome == "answered":
        return f"{bot}: Answered"
    return f"{bot}: {'. '.join(action.text for action in item.actions if not action.looked)}"


def _why(item: AwayItem, bot: str) -> str:
    return f"{bot}: {item.reason}"
