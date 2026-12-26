"""BotDesk's messages in Slack's own form. A bot's words are Markdown, which Slack shows by itself; everything on a card
is plain text, so nothing on it can pretend to be something else.

Slack refuses a whole message for one thing too many in it. What it takes is on docs.slack.dev, page by page listed in
`tests/support/slack_fake.py`, which refuses the same."""

import re
from collections.abc import Sequence
from typing import Any

from src.channels import markdown
from src.channels.base import Button, Card, Field, Text
from src.channels.markdown import Table

LONGEST_MARKDOWN = 12_000  # characters, all of a message's Markdown together
MOST_ROWS, MOST_COLUMNS, LONGEST_TABLES = 100, 20, 10_000  # of a table; characters in all tables of a message
LONGEST_WORDS = 3_500  # a message without blocks; Slack takes 4,000
_LONGEST_PLAIN = 2_900  # one block of plain text holds 3,000
_MOST_BUTTONS = 25  # in one row
_LONGEST_LABEL = 75
# Our mark. Slack also knows a ready-made mark for approvals, which puts buttons into its Activity list next to nothing
# but a title: someone could say yes without seeing to what. It must never be this one.
MARK_NAME = "botdesk_message"

GOES_ON_IN_FILE = "\n\n…\n\n*It goes on in the file below.*"
TABLE_IN_FILE = "*A table with {rows:,} rows and {columns} columns is in the file below.*"

# `<!channel>`, `<!here>`, `<@U123>`, `<#C123>`: Slack would call people. Only these, so `<!DOCTYPE html>` in a bot's
# code stays as it is.
_CALLS_PEOPLE = re.compile(r"<(?=!(?:channel|here|everyone|group|subteam|date)\b|[@#][A-Z0-9])", re.IGNORECASE)


def harmless(text: str) -> str:
    """The same to read, but it calls nobody: an unseen space stands behind the bracket."""
    return _CALLS_PEOPLE.sub("<\u200b", text)


def fitting(text: str) -> tuple[str, bool]:
    """An answer as one message can show it, and whether that's all of it. What Slack wouldn't show (a table that's too
    big, what goes on after the longest message) is named in its place: the whole answer goes along as a file."""
    room = LONGEST_TABLES

    def named(table: Table) -> str | None:
        nonlocal room
        if len(table.rows) <= MOST_ROWS and table.columns <= MOST_COLUMNS and table.size <= room:
            room -= table.size
            return None
        return TABLE_IN_FILE.format(rows=len(table.rows) - 1, columns=table.columns)

    shown, most = markdown.replacing_tables(text, named), LONGEST_MARKDOWN - 500
    if len(shown) > most:
        shown = f"{markdown.beginning(shown, most - len(GOES_ON_IN_FILE))}{GOES_ON_IN_FILE}"
    return shown, shown == text


def plain_pieces(text: str) -> list[str]:
    """An answer without any formatting, cut into messages between its lines."""
    pieces: list[str] = []
    room = 0
    for line in markdown.without_formatting(text).split("\n"):
        for number, part in enumerate(_cut(line)):
            size = len(_escaped(part))
            if pieces and number == 0 and size < room:
                pieces[-1] += f"\n{part}"
                room -= size + 1
            else:
                pieces.append(part)
                room = LONGEST_WORDS - size
    return [piece for piece in pieces if piece.strip()]


def _cut(line: str) -> list[str]:
    """One line in as many parts as it needs, between two words when it can be."""
    parts: list[str] = []
    while (size := len(_escaped(line))) > LONGEST_WORDS:
        end = len(line)
        while size > LONGEST_WORDS:
            end -= max(1, (size - LONGEST_WORDS) // 5)  # one character is written with five at most
            size = len(_escaped(line[:end]))
        space = line.rfind(" ", end // 2, end)
        parts.append(line[: space if space > 0 else end])
        line = line[space + 1 if space > 0 else end :]
    return [*parts, line]


def _escaped(text: str) -> str:
    """The three characters that mean something in Slack's text. So nothing in it is a link or calls anybody."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def shown_name(bot: str) -> str:
    """Never a bare name, or a bot called "Omar Khan" would look like him."""
    return f"{' '.join(bot.split())[:60]} (BotDesk)"


def message(what: Text | Card) -> dict[str, Any]:
    """The arguments of a message that say what's in it. The separate short text is left out on purpose: Slack then
    builds the notification, and what a screen reader says, from the message itself."""
    if isinstance(what, Card):
        return {"blocks": _card(what)}
    said: dict[str, Any]
    if what.plain:  # `mrkdwn` and `parse`: Slack makes nothing of stars, addresses or names in it
        said = {"text": _escaped(what.text), "mrkdwn": False, "parse": "none"}
    else:
        blocks: list[dict[str, Any]] = [{"type": "markdown", "text": harmless(what.text)}]
        if what.hint:
            blocks.append({"type": "context", "elements": [_plain(what.hint)]})
        said = {"blocks": blocks}
    if what.by:
        said["username"] = shown_name(what.by)
    return said


def _card(card: Card) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = [
        {"type": "header", "text": _plain(card.title)}
        if len(card.title) <= 150
        else {"type": "section", "text": _plain(card.title[:_LONGEST_PLAIN]), "expand": True}
    ]
    for each in card.fields:
        blocks += _field(each)
    for piece in _pieces(card.lines):
        # Under fields BotDesk's own words are as small as the names: nothing a value says can look like them.
        if card.fields:
            blocks.append({"type": "context", "elements": [_plain(piece)]})
        else:
            blocks.append({"type": "section", "text": _plain(piece), "expand": True})
    for start in range(0, len(card.buttons), _MOST_BUTTONS):
        row = card.buttons[start : start + _MOST_BUTTONS]
        blocks.append({"type": "actions", "elements": [_button(each, start + n) for n, each in enumerate(row)]})
    return blocks


def _field(field: Field) -> list[dict[str, Any]]:
    """The name small, and the value in a block of its own. Slack refuses a block without text."""
    if not field.value.strip():
        return [{"type": "context", "elements": [_plain(field.name), _plain("empty")]}]
    values = [{"type": "section", "text": _plain(piece), "expand": True} for piece in _pieces([field.value])]
    return [{"type": "context", "elements": [_plain(field.name)]}, *values]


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
