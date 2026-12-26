"""What Slack delivered, in BotDesk's words. Only what a person typed or pressed in their own conversation with the app
gets through; edits, joins, other apps, and everything from anywhere else in Slack is None.

A person's text is theirs only as far as they typed it: a message they forward arrives beside it (`attachments`), and
is left out."""

import html
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from src.channels.base import Envelope, Incoming, Left, Pressed, Said, Sender, TheirFile

# Plain messages, ones with files, and a reply also shown outside its thread. All else (edits, joins…) is dropped.
_TYPED = frozenset({None, "", "file_share", "thread_broadcast"})
REMOVED = "Somebody removed the app in Slack."
KEPT_ELSEWHERE = "It's kept in another app, and I only read files that are in Slack itself."
VOICE = "I can't listen to voice clips yet. Please write it."
_TOKEN = re.compile(r"<([^<>]*)>")


class SlackReads:
    """`channels.base.Reads` for Slack."""

    def read(self, envelope: Envelope, *, team_id: str, own_user_id: str) -> Incoming | None:
        if envelope.kind == "interactive":
            return _press(envelope.body, team_id)
        if envelope.kind != "events_api":
            return None
        event = envelope.body.get("event")
        if not isinstance(event, Mapping):
            return None
        match event.get("type"):
            case "message":
                return _said(event, envelope.body, team_id, own_user_id)
            case "app_uninstalled":
                return Left(REMOVED)
            case "tokens_revoked" if (event.get("tokens") or {}).get("bot"):
                return Left(REMOVED)
            case _:
                return None

    def for_another_app(self, envelope: Envelope, *, own_app_id: str) -> bool:
        meant_for = envelope.body.get("api_app_id")
        return bool(own_app_id and meant_for) and meant_for != own_app_id


def _said(event: Mapping[str, Any], body: Mapping[str, Any], team_id: str, own_user_id: str) -> Said | None:
    user, chat, ts = event.get("user"), event.get("channel"), event.get("ts")
    if not (isinstance(user, str) and isinstance(chat, str) and isinstance(ts, str)):
        return None
    if event.get("channel_type") != "im" or event.get("subtype") not in _TYPED or event.get("hidden"):
        return None
    # Another app wrote it, maybe in a member's name. Nobody typed that, so it counts as nobody's.
    if event.get("bot_id") or event.get("app_id") or event.get("bot_profile") or user in (own_user_id, "USLACKBOT"):
        return None
    at = _moment(ts)
    if at is None:
        return None
    thread = event.get("thread_ts")
    workspaces = {event.get(name) for name in ("user_team", "source_team", "team")} - {None, ""}
    foreign = bool(workspaces - {team_id}) or bool(body.get("is_ext_shared_channel"))
    return Said(
        sender=Sender(user_id=user, team_id=team_id, foreign=foreign),
        chat_id=chat,
        message_id=ts,
        thread_id=thread if isinstance(thread, str) and thread != ts else None,
        text=plain_text(str(event.get("text") or ""), own_user_id=own_user_id),
        at=at,
        files=[_file(each) for each in event.get("files") or [] if isinstance(each, Mapping)],
        left_out=any(_is_shared(each) for each in event.get("attachments") or []),
    )


def _is_shared(attachment: Any) -> bool:
    """Somebody else's words, forwarded. A message that's read back also has the preview Slack made of a link in it,
    which nobody sent: that one names its page, and a shared message says that it is one. (Slack doesn't document
    these fields: docs/testing/slack.md has it on the list.)"""
    if not isinstance(attachment, Mapping):
        return False
    if attachment.get("is_share") or attachment.get("is_msg_unfurl"):
        return True
    return not (attachment.get("from_url") or attachment.get("original_url"))


def _press(body: Mapping[str, Any], team_id: str) -> Pressed | None:
    if body.get("type") != "block_actions":
        return None
    actions, user, place = body.get("actions") or [], body.get("user") or {}, body.get("container") or {}
    message = body.get("message") or {}
    if not actions or not isinstance(user.get("id"), str):
        return None
    pressed = actions[0]
    chat, ts = place.get("channel_id") or (body.get("channel") or {}).get("id"), place.get("message_ts")
    at = _moment(str(pressed.get("action_ts", "")))
    if not isinstance(chat, str) or not isinstance(ts, str) or at is None:
        return None
    thread = place.get("thread_ts") or message.get("thread_ts")
    # A press always says whose workspace its person belongs to. One that doesn't is nobody's.
    foreign = user.get("team_id") != team_id
    return Pressed(
        sender=Sender(
            user_id=user["id"],
            team_id=team_id,
            foreign=foreign,
            shown_name=str(user.get("username") or user.get("name") or "")[:200],
        ),
        chat_id=chat,
        message_id=ts,
        thread_id=str(thread) if thread and thread != ts else None,
        action=str(pressed.get("action_id", "")).partition(".")[0],
        value=str(pressed.get("value") or ""),
        at=at,
    )


def _file(file: Mapping[str, Any]) -> TheirFile:
    trouble = None
    if file.get("is_external") or file.get("mode") in ("external", "tombstone", "hidden_by_limit"):
        trouble = KEPT_ELSEWHERE
    elif file.get("subtype") == "slack_audio" or str(file.get("mimetype", "")).startswith("audio/"):
        trouble = VOICE
    size = file.get("size")
    return TheirFile(
        id=str(file.get("id", "")),
        name=str(file.get("name") or file.get("title") or "file"),
        size=size if isinstance(size, int) else 0,
        content_type=str(file["mimetype"]) if file.get("mimetype") else None,
        url=str(file.get("url_private_download") or file.get("url_private") or ""),
        trouble=trouble,
    )


def _moment(ts: str) -> datetime | None:
    try:
        return datetime.fromtimestamp(float(ts), UTC)
    except (ValueError, OverflowError, OSError):
        return None


def plain_text(text: str, *, own_user_id: str = "") -> str:
    """Slack's text as people see it, with every link's real address: a label that says something else stands before
    it, so neither can hide the other."""
    pieces: list[str] = []
    end = 0
    for found in _TOKEN.finditer(text):
        pieces += [html.unescape(text[end : found.start()]), _token(found.group(1), own_user_id)]
        end = found.end()
    pieces.append(html.unescape(text[end:]))
    return "".join(pieces).strip()


def _token(inside: str, own_user_id: str) -> str:
    target, _, label = inside.partition("|")
    target, label = html.unescape(target), html.unescape(label)
    if target.startswith("@"):
        return "" if target[1:] == own_user_id else f"@{label or 'someone'}"
    if target.startswith("#"):
        return f"#{label or 'a-channel'}"
    if target.startswith("!"):  # <!here>, <!subteam^S1|@designers>, <!date^…|Tuesday>
        return label or f"@{target[1:].partition('^')[0]}"
    shown = target.removeprefix("mailto:").removeprefix("tel:")
    if not label or _same_address(label, shown):
        return shown
    return f"{label} ({shown})"


def _same_address(label: str, address: str) -> bool:
    """`example.com` for `https://example.com/`: nothing a person would have to be told."""
    bare = re.sub(r"^https?://", "", address, flags=re.IGNORECASE).rstrip("/")
    return re.sub(r"^https?://", "", label.strip(), flags=re.IGNORECASE).rstrip("/") == bare
