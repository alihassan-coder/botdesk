"""BotDesk's messages in Slack's own form. A bot's words are Markdown, which Slack shows by itself; everything on a card
is plain text, so nothing on it can pretend to be something else."""

import re
from collections.abc import Sequence
from typing import Any

from src.channels.base import Button, Card, Text

LONGEST_MARKDOWN = 12_000  # characters, all of a message's Markdown together
_LONGEST_PLAIN = 2_900  # one block of plain text holds 3,000
_MOST_BUTTONS = 25  # in one row
_LONGEST_LABEL = 75
# Our mark. Slack also knows a ready-made mark for approvals, which puts buttons into its Activity list next to nothing
# but a title: someone could say yes without seeing to what. It must never be this one.
MARK_NAME = "botdesk_message"

# `<!channel>`, `<!here>`, `<@U123>`, `<#C123>`: Slack would call people. Only these, so `<!DOCTYPE html>` in a bot's
# code stays as it is.
_CALLS_PEOPLE = re.compile(r"<(?=!(?:channel|here|everyone|group|subteam|date)\b|[@#][A-Z0-9])", re.IGNORECASE)


def harmless(text: str) -> str:
    """The same to read, but it calls nobody: an unseen space stands behind the bracket."""
    return _CALLS_PEOPLE.sub("<\u200b", text)


def shown_name(bot: str) -> str:
    """Never a bare name, or a bot called "Omar Khan" would look like him."""
    return f"{' '.join(bot.split())[:60]} (BotDesk)"


def message(what: Text | Card) -> dict[str, Any]:
    """The arguments of a message that say what's in it. The separate short text is left out on purpose: Slack then
    builds the notification, and what a screen reader says, from the message itself."""
    if isinstance(what, Card):
        return {"blocks": _card(what)}
    blocks: list[dict[str, Any]] = [{"type": "markdown", "text": harmless(what.text)}]
    if what.hint:
        blocks.append({"type": "context", "elements": [_plain(what.hint)]})
    said: dict[str, Any] = {"blocks": blocks}
    if what.by:
        said["username"] = shown_name(what.by)
    return said


def _card(card: Card) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = [
        {"type": "header", "text": _plain(card.title)}
        if len(card.title) <= 150
        else {"type": "section", "text": _plain(card.title[:_LONGEST_PLAIN]), "expand": True}
    ]
    blocks += [{"type": "section", "text": _plain(piece), "expand": True} for piece in _pieces(card.lines)]
    for start in range(0, len(card.buttons), _MOST_BUTTONS):
        row = card.buttons[start : start + _MOST_BUTTONS]
        blocks.append({"type": "actions", "elements": [_button(each, start + n) for n, each in enumerate(row)]})
    return blocks


def _pieces(lines: Sequence[str]) -> list[str]:
    """As few blocks as they fit in, nothing left out."""
    pieces: list[str] = []
    for line in lines:
        for start in range(0, len(line), _LONGEST_PLAIN):
            part = line[start : start + _LONGEST_PLAIN]
            if pieces and start == 0 and len(pieces[-1]) + 1 + len(part) <= _LONGEST_PLAIN:
                pieces[-1] += f"\n{part}"
            else:
                pieces.append(part)
    return pieces


def _plain(text: str) -> dict[str, Any]:
    return {"type": "plain_text", "text": text, "emoji": False}


def _button(button: Button, number: int) -> dict[str, Any]:
    """Each in a row needs an id of its own: the number after the dot, which nobody reads back."""
    made: dict[str, Any] = {
        "type": "button",
        "text": _plain(button.label[:_LONGEST_LABEL]),
        "action_id": f"{button.action or 'open'}.{number}",
    }
    if button.value:
        made["value"] = button.value
    if button.url:
        made["url"] = button.url
    if button.look:
        made["style"] = button.look
    return made
