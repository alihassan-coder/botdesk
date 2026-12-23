"""Slash commands (GLOSSARY): a message that starts with a known `/name`, like `/summarize`.

This module is the one place that knows them. Every app reads the same list from the API, so web,
desktop and mobile show the same menu, and a new command is added here once:

- **app** commands (`/help`, `/stop`, `/forget`, `/routine`, `/approvals`) are done by the app
  itself (a list, a screen, a form) and are never sent;
- **task** commands are sent as an ordinary message. The bot reads them as a clear instruction,
  through the same run as any message, so approvals, taint, levels and limits all apply as usual;
- **direct** commands (`/new`) are sent and BotDesk acts on them itself; no bot replies.

A message keeps what the person typed as its text (so previews, search and Up still work) and adds
a `slash-command` part with the command's name and words, which is what a run reads.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from src.core.errors import BadRequest
from src.schemas.slash_command import SlashCommandKind

SLASH_COMMAND_PART = "slash-command"


@dataclass(frozen=True)
class SlashCommand:
    name: str  # lowercase letters and dashes, typed after the slash
    title: str  # what the menu shows
    description: str  # one line: what happens
    kind: SlashCommandKind
    args_hint: str = ""  # an example of the words after the name; empty: it takes none
    # Task commands: what the bot reads, given the words typed after the name and whether the bot's
    # memory is on (so /remember never claims to save what won't be saved).
    instruction: Callable[[str, bool], str] | None = None


def _then(args: str) -> str:
    return f"\n\nThey added: {args}" if args else ""


def _summarize(args: str, _memory_on: bool) -> str:
    return (
        "The person used /summarize. Summarise this chat so far for them, as short bullet points under "
        "three headings: what was decided, what's still open, and the next steps (who does what). Use only "
        "what was said here, and say so if there's too little to summarise." + _then(args)
    )


def _research(args: str, _memory_on: bool) -> str:
    if not args:
        return "The person used /research without a question. Ask them, in one line, what to research."
    return (
        "The person used /research. Research this thoroughly before answering:\n\n"
        f"{args}\n\n"
        "Work like a careful researcher: first split it into the questions to answer. If you have "
        "web__helpers, always use it here, with one of those questions for each helper, all in one call; "
        "read more yourself only where their findings leave a gap or disagree. Without it, search and read "
        "several independent sources with your tools (not just the first result). Compare what they say, "
        "and note where they disagree or where facts may be out of date. Then answer with a short "
        "summary first, the details under clear headings, and a numbered list of the sources you used, "
        "each with its address. Say plainly what you couldn't confirm. If you have no tool that can search "
        "or read the web, say so and answer only from what you already know, marked as such."
    )


def _remember(args: str, memory_on: bool) -> str:
    if not memory_on:
        return (
            "The person used /remember, but your memory is turned off, so nothing will be saved. Tell them "
            "that in one line, and that an admin can turn it on in your details (Memory)."
        )
    if not args:
        return "The person used /remember without saying what. Ask them, in one line, what to remember."
    return (
        "The person used /remember. They want you to remember this about them and how they like things "
        f"done, from now on:\n\n{args}\n\n"
        "Reply with one short line confirming what you'll remember, in your own words. Do nothing else."
    )


CATALOGUE: tuple[SlashCommand, ...] = (
    SlashCommand("help", "Help", "See every slash command and what it does.", "app"),
    SlashCommand(
        "summarize",
        "Summarize",
        "Decisions, open questions and next steps from this chat.",
        "task",
        args_hint="focus on the launch dates",
        instruction=_summarize,
    ),
    SlashCommand(
        "research",
        "Research",
        "Deep research from several sources, with a report and links.",
        "task",
        args_hint="best CRM for a 10-person team",
        instruction=_research,
    ),
    SlashCommand(
        "remember",
        "Remember",
        "Teach the bot something about you, kept for later chats.",
        "task",
        args_hint="I like short replies",
        instruction=_remember,
    ),
    SlashCommand("forget", "Forget", "Find what the bot remembers and remove it.", "app", args_hint="my old address"),
    SlashCommand(
        "routine",
        "Routine",
        "Have the bot do something on a schedule.",
        "app",
        args_hint="check my inbox every morning",
    ),
    SlashCommand("approvals", "Approvals", "See what's waiting for your OK.", "app"),
    SlashCommand("new", "New conversation", "Start fresh: the bot stops reading the messages above.", "direct"),
    SlashCommand("stop", "Stop", "Stop the bot's reply now.", "app"),
)
_BY_NAME = {command.name: command for command in CATALOGUE}

# A slash at the very start, a name, then the end or a space: "/etc/hosts" and "//x" aren't commands.
_COMMAND = re.compile(r"^/([a-z][a-z-]*)(?:\s+(.*))?$", re.IGNORECASE | re.DOTALL)


def catalogue() -> tuple[SlashCommand, ...]:
    return CATALOGUE


def parse(text: str) -> tuple[SlashCommand, str] | None:
    """The command a message starts with and the words after it, or None for ordinary text."""
    match = _COMMAND.match(text.strip())
    if match is None or (command := _BY_NAME.get(match.group(1).lower())) is None:
        return None
    return command, (match.group(2) or "").strip()


def message_part(text: str) -> dict[str, str] | None:
    """The `slash-command` part a sent message gets, or None for ordinary text. An app command is
    refused: the app does it (Stop, the help list) and nothing is sent."""
    found = parse(text)
    if found is None:
        return None
    command, args = found
    if command.kind == "app":
        raise BadRequest(f"/{command.name} works in the app and isn't sent to the bot.")
    return {"type": SLASH_COMMAND_PART, "name": command.name, "args": args}


def instruction_of(parts: list[dict[str, Any]], *, memory_on: bool = True) -> str | None:
    """What a run reads for a message sent with a task command, or None if it wasn't one (or the
    command has since been removed: then the message's text is read as written)."""
    part = next((p for p in parts if p.get("type") == SLASH_COMMAND_PART), None)
    command = _BY_NAME.get(str(part.get("name"))) if part else None
    if part is None or command is None or command.instruction is None:
        return None
    return command.instruction(str(part.get("args") or ""), memory_on)
