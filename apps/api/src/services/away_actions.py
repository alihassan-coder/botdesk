"""What a run's successful tool calls amount to, in plain words, for the away report: "Sent 3 emails",
"Saved report.pdf", "Read web pages".

Pure functions over what `tool_executions` recorded, never over what a model wrote. A call that only
looked something up (`looked`) isn't work done: the report shows it as what an answer rests on.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from src.plugins.registry import ToolRegistry
from src.plugins.team import is_team_tool

SAVED_FILE = "files.save"
MAX_TITLE = 80


@dataclass(frozen=True)
class ToolCount:
    """How many times a run successfully used one tool."""

    tool: str
    risk: str
    count: int


@dataclass(frozen=True)
class Did:
    text: str
    count: int
    looked: bool = False  # it only read or searched
    saved_files: bool = False  # its files are listed next to it


Phrase = tuple[str, str]  # for once, and for more ("{n}" is how many)

_PAGES: Phrase = ("Read a web page", "Read web pages")
_PAGE_STEPS: Phrase = ("Took a step on a web page", "Took {n} steps on web pages")
_EMAILS_READ: Phrase = ("Looked through email", "Looked through email")
_SENT: Phrase = ("Sent an email", "Sent {n} emails")
_ON_COMPUTER: Phrase = ("Looked around its computer", "Looked around its computer")
_DOWNLOADED: Phrase = ("Downloaded a file", "Downloaded {n} files")
_SCREENSHOTS: Phrase = ("Saved a screenshot", "Saved {n} screenshots")
_READ_FILES: Phrase = ("Read a file", "Read files")
_BOT_CHANGED: Phrase = ("Changed a bot's settings", "Made {n} changes to bots")

# The tools BotDesk ships. Tools that mean the same to a person share a phrase and are counted together.
_PHRASES: dict[str, Phrase] = {
    "gmail.send": _SENT,
    "gmail.send_draft": _SENT,
    "gmail.create_draft": ("Drafted an email", "Drafted {n} emails"),
    "gmail.archive": ("Archived an email", "Archived {n} emails"),
    "gmail.trash": ("Moved an email to Trash", "Moved {n} emails to Trash"),
    "gmail.add_labels": ("Labeled an email", "Labeled {n} emails"),
    "gmail.remove_labels": ("Took a label off an email", "Took labels off {n} emails"),
    "gmail.search": _EMAILS_READ,
    "gmail.read_thread": _EMAILS_READ,
    "gmail.read_attachment": _EMAILS_READ,
    "gmail.list_labels": _EMAILS_READ,
    "gmail.list_drafts": _EMAILS_READ,
    "files.delete": ("Deleted a file", "Deleted {n} files"),
    "files.read": _READ_FILES,
    "files.list": _READ_FILES,
    "browser.open": _PAGES,
    "browser.read": _PAGES,
    "browser.follow": _PAGES,
    "browser.search": _PAGES,
    "browser.back": _PAGES,
    "browser.click": _PAGE_STEPS,
    "browser.type": _PAGE_STEPS,
    "browser.choose": _PAGE_STEPS,
    "browser.screenshot": _SCREENSHOTS,
    "browser.download": _DOWNLOADED,
    "brave-search.search": ("Searched the web", "Searched the web {n} times"),
    "computer.run": ("Ran a command on its computer", "Ran {n} commands on its computer"),
    "computer.start_app": ("Started an app on its computer", "Started {n} apps on its computer"),
    "computer.stop_app": ("Stopped an app on its computer", "Stopped {n} apps on its computer"),
    "computer.preview": ("Shared a preview link", "Shared {n} preview links"),
    "computer.upload": ("Copied a file to its computer", "Copied {n} files to its computer"),
    "computer.download": _DOWNLOADED,
    "computer.screenshot": _SCREENSHOTS,
    "computer.inspect": _ON_COMPUTER,
    "computer.app_logs": _ON_COMPUTER,
    "computer.open": _ON_COMPUTER,
    "platform.create_bot": ("Created a bot", "Created {n} bots"),
    "platform.edit_bot": _BOT_CHANGED,
    "platform.set_security_level": _BOT_CHANGED,
    "platform.set_budget": _BOT_CHANGED,
    "platform.switch_tool_on": _BOT_CHANGED,
    "platform.switch_tool_off": _BOT_CHANGED,
    "platform.delete_bot": ("Deleted a bot", "Deleted {n} bots"),
    "platform.create_routine": ("Created a routine", "Created {n} routines"),
    "platform.pause_routine": ("Paused a routine", "Paused {n} routines"),
    "platform.resume_routine": ("Resumed a routine", "Resumed {n} routines"),
    "platform.delete_routine": ("Deleted a routine", "Deleted {n} routines"),
    # The demo plugin sends nothing: never let it read as a real email.
    "demo.send_email": ("Sent a pretend email", "Sent {n} pretend emails"),
    "demo.draft_email": ("Drafted a pretend email", "Drafted {n} pretend emails"),
    "demo.create_note": ("Created a note", "Created {n} notes"),
}

_LOOKING = frozenset({_PAGES, _EMAILS_READ, _ON_COMPUTER, _READ_FILES, _PHRASES["brave-search.search"]})

# A local agent's steps (`local.<agent>.<tool>`): its tools have the agent's own names, so what they did
# is read from their risk class (`local_turn_service.KIND_RISK`).
_LOCAL_LOOKED: Phrase = ("Read files on your computer", "Read files on your computer")
_LOCAL_EDITED: Phrase = ("Changed a file on your computer", "Made {n} file changes on your computer")
_LOCAL_STEPS: Phrase = ("Took a step on your computer", "Took {n} steps on your computer")


def describe(counts: Iterable[ToolCount], files: list[str], registry: ToolRegistry) -> list[Did]:
    """The run's successful calls as a few lines: what it did first, then what it only looked at, each in
    the order it first happened. `files`: the names of the files it saved that are still there."""
    totals: dict[tuple[Phrase, bool], int] = {}
    saves = 0
    for used in counts:
        if is_team_tool(used.tool):
            continue  # a handoff is shown as its task
        if used.tool == SAVED_FILE:
            saves += used.count
            continue
        phrase = _phrase(used, registry)
        key = (phrase, _only_looked(used, phrase, registry))
        totals[key] = totals.get(key, 0) + used.count
    lines = [
        Did(text=(once if count == 1 else more).format(n=count), count=count, looked=looked)
        for ((once, more), looked), count in totals.items()
    ]
    if saves:
        lines.insert(0, Did(text=_saved(saves, files), count=saves, saved_files=True))
    return [line for line in lines if not line.looked] + [line for line in lines if line.looked]


def _only_looked(used: ToolCount, phrase: Phrase, registry: ToolRegistry) -> bool:
    """By the risk the tool declares: the recorded one says "external-send" for a page opened after the run
    read outside text (ADR 0004 §5), and opening a page still isn't work done."""
    if phrase in _LOOKING:
        return True
    if phrase == _SCREENSHOTS:
        return False  # it changes nothing where it looked, but it leaves a file
    tool = registry.get(used.tool)
    return (tool.spec.risk if tool else used.risk) == "read"


def _saved(saves: int, files: list[str]) -> str:
    names = [path.rsplit("/", 1)[-1] for path in files]
    if len(names) == 1:
        return f"Saved {names[0]}"
    # Saving the same file again is one file; one saved over since isn't listed, so say what was done.
    return f"Saved {len(names) or saves} files" if (len(names) or saves) > 1 else "Saved a file"


def _phrase(used: ToolCount, registry: ToolRegistry) -> Phrase:
    if known := _PHRASES.get(used.tool):
        return known
    if used.tool.startswith("local."):
        by_risk: Callable[[str], Phrase] = {"read": _LOCAL_LOOKED, "write-external": _LOCAL_EDITED}.get
        return by_risk(used.risk) or _LOCAL_STEPS
    return _by_title(used.tool, registry)


def _by_title(name: str, registry: ToolRegistry) -> Phrase:
    """Any other app's tool, by the name people see: Used “Create issue” in Linear."""
    tool = registry.get(name)
    title = tool.spec.title if tool else name.rsplit(".", 1)[-1].replace("_", " ").capitalize()
    plugin = registry.plugin(tool.plugin_id) if tool else None
    # Braces out: the title goes through `format`, and an MCP server wrote it.
    title = " ".join(title.replace("{", "").replace("}", "").split())[:MAX_TITLE]
    where = f" in {plugin.name.replace('{', '').replace('}', '')}" if plugin else ""
    once = f"Used “{title}”{where}"
    return once, f"{once}, {{n}} times"
