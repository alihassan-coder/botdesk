"""Email templates: plain HTML with inline CSS (what email clients render), plus a text version.

One layout for every email: the "botdesk" wordmark as text (no images to block), one short
paragraph, one button, the link again as text, and a line for people who didn't ask for it.
Anything a person typed (names, organization names) is escaped before it goes into HTML.
"""

from dataclasses import dataclass
from html import escape

from botdesk_plugin_sdk import show_hidden

type Email = tuple[str, str, str]  # (subject, html, text)

INK = "#0E0E14"
ACCENT = "#3B30FF"
MUTED = "#5B5B6B"
FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif"
IGNORE_LINE = "If you didn't ask for this, ignore this email."


def _layout(*, paragraph_html: str, button: str, url: str) -> str:
    link = escape(url, quote=True)
    return f"""<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"></head>
<body style="margin:0;padding:0;background:#F6F6F8;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#F6F6F8;padding:32px 16px;">
    <tr><td align="center">
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:480px;background:#FFFFFF;border-radius:12px;padding:32px;font-family:{FONT};color:{INK};">
        <tr><td style="font-size:22px;font-weight:800;letter-spacing:-0.5px;color:{INK};padding-bottom:24px;">botdesk</td></tr>
        <tr><td style="font-size:16px;line-height:24px;color:{INK};padding-bottom:24px;">{paragraph_html}</td></tr>
        <tr><td style="padding-bottom:24px;">
          <a href="{link}" style="display:inline-block;background:{ACCENT};color:#FFFFFF;font-size:15px;font-weight:600;text-decoration:none;padding:12px 20px;border-radius:8px;">{escape(button)}</a>
        </td></tr>
        <tr><td style="font-size:13px;line-height:20px;color:{MUTED};padding-bottom:16px;">Or open this link:<br><a href="{link}" style="color:{ACCENT};word-break:break-all;">{link}</a></td></tr>
        <tr><td style="font-size:13px;line-height:20px;color:{MUTED};">{IGNORE_LINE}</td></tr>
      </table>
    </td></tr>
  </table>
</body>
</html>
"""


def _text(*, paragraph: str, button: str, url: str) -> str:
    return f"botdesk\n\n{paragraph}\n\n{button}: {url}\n\n{IGNORE_LINE}\n"


def _one_line(subject: str) -> str:
    """Names go into the subject; a line break there must not start a new header."""
    return " ".join(subject.split())


def password_reset_email(*, url: str, minutes: int) -> Email:
    paragraph = (
        f"Someone asked to reset the password for your BotDesk account. The link works for {minutes} minutes, once."
    )
    button = "Reset password"
    return (
        "Reset your BotDesk password",
        _layout(paragraph_html=escape(paragraph), button=button, url=url),
        _text(paragraph=paragraph, button=button, url=url),
    )


def approval_reminder_email(*, bot_name: str, title: str, summary: str, hours_left: int, url: str) -> Email:
    """An approval still waiting for you. `summary` is what the bot asked to do, in its own words: escaped,
    and cut short."""
    # As on the approval card: hidden and reversing characters show as [U+202E], so the email reads as what runs.
    title, summary = show_hidden(" ".join(title.split()))[:80], show_hidden(" ".join(summary.split()))
    summary = summary if len(summary) <= 200 else summary[:199] + "…"
    left = f"{hours_left} hour" + ("" if hours_left == 1 else "s")
    paragraph = f"{bot_name} is still waiting for your OK: {summary} If nobody answers in {left}, it counts as no."
    paragraph_html = (
        f"<strong>{escape(bot_name)}</strong> is still waiting for your OK: {escape(summary)} "
        f"If nobody answers in {left}, it counts as no."
    )
    button = "Review it"
    return (
        _one_line(f"{bot_name} is waiting for your OK: {title}"),
        _layout(paragraph_html=paragraph_html, button=button, url=url),
        _text(paragraph=paragraph, button=button, url=url),
    )


def invitation_email(*, inviter_name: str, org_name: str, url: str) -> Email:
    paragraph = f"{inviter_name} invited you to join {org_name} on BotDesk, where your team works with AI bots."
    paragraph_html = (
        f"<strong>{escape(inviter_name)}</strong> invited you to join <strong>{escape(org_name)}</strong> "
        "on BotDesk, where your team works with AI bots."
    )
    button = "Accept invite"
    return (
        _one_line(f"{inviter_name} invited you to {org_name} on BotDesk"),
        _layout(paragraph_html=paragraph_html, button=button, url=url),
        _text(paragraph=paragraph, button=button, url=url),
    )


@dataclass(frozen=True)
class AwayLine:
    """One line of the daily email: "Morning triage" and "Inbox Manager: Archived 41 emails"."""

    title: str
    detail: str


type AwaySection = tuple[str, list[AwayLine], int]  # heading, its lines, how many more there are


def confirm_daily_email(*, url: str) -> Email:
    """Goes to an address nobody has proved is theirs, so it repeats nothing anyone typed."""
    paragraph = (
        "Somebody switched on a daily email from BotDesk to this address: what their bots did, once a day. "
        "If that was you, confirm it and it starts. If it wasn't, do nothing and you won't get it."
    )
    button = "Yes, send it to me"
    return (
        "Confirm your daily email from BotDesk",
        _layout(paragraph_html=escape(paragraph), button=button, url=url),
        _text(paragraph=paragraph, button=button, url=url),
    )


def away_email(*, org_name: str, headline: str, sections: list[AwaySection], url: str, unsubscribe_url: str) -> Email:
    """The away report as an email: the same groups, a few lines each, and a link to the rest. Everything
    in it was typed by people or came from outside, so it's escaped; hidden characters were shown before."""
    link, stop = escape(url, quote=True), escape(unsubscribe_url, quote=True)
    blocks = "".join(_away_block(*section) for section in sections)
    html = f"""<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"></head>
<body style="margin:0;padding:0;background:#F6F6F8;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#F6F6F8;padding:32px 16px;">
    <tr><td align="center">
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:480px;background:#FFFFFF;border-radius:12px;padding:32px;font-family:{FONT};color:{INK};">
        <tr><td style="font-size:22px;font-weight:800;letter-spacing:-0.5px;color:{INK};padding-bottom:24px;">botdesk</td></tr>
        <tr><td style="font-size:18px;line-height:26px;font-weight:600;color:{INK};padding-bottom:4px;">{escape(headline)}</td></tr>
        <tr><td style="font-size:13px;line-height:20px;color:{MUTED};padding-bottom:20px;">In {escape(org_name)}</td></tr>
        {blocks}
        <tr><td style="padding:4px 0 24px;">
          <a href="{link}" style="display:inline-block;background:{ACCENT};color:#FFFFFF;font-size:15px;font-weight:600;text-decoration:none;padding:12px 20px;border-radius:8px;">Open BotDesk</a>
        </td></tr>
        <tr><td style="font-size:13px;line-height:20px;color:{MUTED};">You get this because you switched on the daily email for {escape(org_name)}. <a href="{stop}" style="color:{MUTED};">Stop these emails</a></td></tr>
      </table>
    </td></tr>
  </table>
</body>
</html>
"""
    text = "\n\n".join(
        [
            "botdesk",
            f"{headline}\nIn {org_name}",
            *(
                "\n".join([title, *(f"- {_plain(line)}" for line in lines), *_more(more)])
                for title, lines, more in sections
            ),
            f"Open BotDesk: {url}",
            f"You get this because you switched on the daily email. Stop these emails: {unsubscribe_url}\n",
        ]
    )
    return _one_line(headline), html, text


def _plain(line: AwayLine) -> str:
    return f"{line.title} ({line.detail})" if line.detail else line.title


def _more(more: int) -> list[str]:
    return [f"- and {more} more"] if more else []


def _away_block(title: str, lines: list[AwayLine], more: int) -> str:
    rows = "".join(
        f'<div style="padding-bottom:10px;font-size:15px;line-height:22px;">{escape(line.title)}'
        + (
            f'<br><span style="font-size:13px;line-height:20px;color:{MUTED};">{escape(line.detail)}</span>'
            if line.detail
            else ""
        )
        + "</div>"
        for line in lines
    )
    rest = f'<div style="font-size:13px;line-height:20px;color:{MUTED};">and {more} more</div>' if more else ""
    return (
        f'<tr><td style="padding-bottom:16px;"><div style="font-size:13px;line-height:20px;font-weight:600;'
        f'color:{MUTED};padding-bottom:6px;">{escape(title)}</div>{rows}{rest}</td></tr>'
    )
