"""What a run's tool calls amount to, in plain words, for the away report: "Sent 3 emails", "Saved
report.pdf", "Read web pages" (`describe`), and what didn't happen: "1 email wasn't sent", "Nobody
approved: Send an email" (`describe_problems`).

Pure functions over what `tool_executions` recorded, never over what a model wrote. A call that only
looked something up (`looked`) isn't work done: the report shows it as what an answer rests on. Neither is
an MCP tool still on the risk every new one gets, because nobody has said yet what it does.
"""

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

from src.plugins.files import FILES_SEND
from src.plugins.registry import ToolRegistry
from src.plugins.team import is_team_tool
from src.plugins.workshop import WORKSHOP_WRITE
from src.services.mcp_server_service import is_mcp_plugin
from src.services.own_api_tools import is_own_api
from src.services.undo_marks import Mark

SAVED_FILES = frozenset({"files.save", FILES_SEND, WORKSHOP_WRITE})
MAX_TITLE = 80


@dataclass(frozen=True)
class ToolCount:
    """How many times a run successfully used one tool."""

    tool: str
    risk: str
    count: int
    marks: tuple[Mark, ...] = ()  # what the reader can undo of it, and what was undone (ADR 0051)


type Ended = Literal["done", "failed", "unfit", "not_allowed", "turned_down", "expired"]


@dataclass(frozen=True)
class Call:
    """One recorded call and how it ended. "unfit": its arguments didn't fit, so it was never tried;
    "not_allowed": by the bot's rules; "turned_down" and "expired": by people, or because nobody answered."""

    tool: str
    risk: str
    ended: Ended
    args_hash: str = ""
    asked: str = ""  # what people were asked to approve: "Send an email"
    by_the_reader: bool = False  # the member reading the report turned it down
    mark: Mark | None = None  # whether the reader can undo it, or somebody has


@dataclass(frozen=True)
class Problem:
    """Something that was tried or asked for and didn't happen. `known`: it leaves nothing undone that the
    member doesn't know of (a page that didn't open, something they turned down themselves)."""

    text: str
    known: bool = False


@dataclass(frozen=True)
class Did:
    text: str
    count: int
    looked: bool = False  # it only read or searched, or nobody has said what the tool does
    saved_files: bool = False  # its files are listed next to it
    marks: tuple[Mark, ...] = ()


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

# An organization's own API (ADR 0060), by its tool.
_OWN_API: dict[str, Phrase] = {
    "look_up": ("Looked up how {app} works", "Looked up how {app} works"),
    "read": ("Read from {app}", "Read from {app}"),
    "change": ("Changed something in {app}", "Made {n} changes in {app}"),
    "delete": ("Deleted something in {app}", "Deleted {n} things in {app}"),
}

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
    "files.edit": ("Changed a file", "Changed files {n} times"),
    "files.read": _READ_FILES,
    "files.search": _READ_FILES,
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
    "follow-ups.set": ("Set a follow-up", "Set {n} follow-ups"),
    "follow-ups.cancel": ("Cancelled a follow-up", "Cancelled {n} follow-ups"),
    "follow-ups.list": ("Looked at its follow-ups", "Looked at its follow-ups {n} times"),
    # The demo plugin sends nothing: never let it read as a real email.
    "demo.send_email": ("Sent a pretend email", "Sent {n} pretend emails"),
    "demo.draft_email": ("Drafted a pretend email", "Drafted {n} pretend emails"),
    "demo.create_note": ("Created a note", "Created {n} notes"),
}

# What to say when they fail. Any other tool: “Create issue” in Linear didn't work.
_FAILED: dict[Phrase, Phrase] = {
    _SENT: ("1 email wasn't sent", "{n} emails weren't sent"),
    _PHRASES["gmail.create_draft"]: ("1 email wasn't drafted", "{n} emails weren't drafted"),
    _PHRASES["gmail.archive"]: ("1 email wasn't archived", "{n} emails weren't archived"),
    _PHRASES["gmail.trash"]: ("1 email wasn't moved to Trash", "{n} emails weren't moved to Trash"),
    _PAGES: ("A web page didn't open", "{n} web pages didn't open"),
    _PAGE_STEPS: ("A step on a web page didn't work", "{n} steps on web pages didn't work"),
    _PHRASES["brave-search.search"]: ("A web search didn't work", "{n} web searches didn't work"),
    _PHRASES["computer.run"]: ("1 command on its computer failed", "{n} commands on its computer failed"),
    _DOWNLOADED: ("1 file wasn't downloaded", "{n} files weren't downloaded"),
}
_SAVE_FAILED: Phrase = ("1 file wasn't saved", "{n} files weren't saved")

_LOOKING = frozenset({_PAGES, _EMAILS_READ, _ON_COMPUTER, _READ_FILES, _PHRASES["brave-search.search"]})

# A local agent's steps (`local.<agent>.<tool>`): its tools have the agent's own names, so what they did
# is read from their risk class (`local_turn_service.KIND_RISK`).
_LOCAL_LOOKED: Phrase = ("Read files on your computer", "Read files on your computer")
_LOCAL_EDITED: Phrase = ("Changed a file on your computer", "Made {n} file changes on your computer")
_LOCAL: dict[str, Phrase] = {"read": _LOCAL_LOOKED, "write-external": _LOCAL_EDITED}
_LOCAL_STEPS: Phrase = ("Took a step on your computer", "Took {n} steps on your computer")


def describe(counts: Iterable[ToolCount], files: list[str], registry: ToolRegistry) -> list[Did]:
    """The run's successful calls as a few lines: what it did first, then what it only looked at, each in
    the order it first happened. `files`: the names of the files it saved that are still there."""
    totals: dict[tuple[Phrase, bool], int] = {}
    marks: dict[tuple[Phrase, bool], tuple[Mark, ...]] = {}
    saves = 0
    saved: tuple[Mark, ...] = ()
    for used in counts:
        if is_team_tool(used.tool):
            continue  # a handoff is shown as its task
        if used.tool in SAVED_FILES:
            saves += used.count
            saved += used.marks
            continue
        phrase = _phrase(used, registry)
        key = (phrase, _only_looked(used, phrase, registry) or _nobody_said_what_it_does(used, registry))
        totals[key] = totals.get(key, 0) + used.count
        marks[key] = marks.get(key, ()) + used.marks
    lines = [
        Did((once if count == 1 else more).format(n=count), count, looked, marks=marks[(once, more), looked])
        for ((once, more), looked), count in totals.items()
    ]
    if saves:
        lines.insert(0, Did(text=_saved(saves, files), count=saves, saved_files=True, marks=saved))
    return [line for line in lines if not line.looked] + [line for line in lines if line.looked]


def succeeded(calls: Iterable[Call]) -> list[ToolCount]:
    """The calls that did what they were asked, counted by tool, in the order each first happened."""
    alike: dict[tuple[str, str], list[Call]] = {}
    for call in calls:
        if call.ended == "done":
            alike.setdefault((call.tool, call.risk), []).append(call)
    return [
        ToolCount(tool, risk, len(done), marks=tuple(call.mark for call in done if call.mark is not None))
        for (tool, risk), done in alike.items()
    ]


def describe_problems(calls: Sequence[Call], registry: ToolRegistry) -> list[Problem]:
    """What was tried or asked for and didn't happen, a line for each kind. Not what went through after all:
    the same call done on another try, or a tool that worked once its arguments were right."""
    done = {(call.tool, call.args_hash) for call in calls if call.ended == "done"}
    tools_that_worked = {tool for tool, _ in done}
    lines: Counter[tuple[Phrase, bool]] = Counter()
    for call in calls:
        if call.ended == "done" or is_team_tool(call.tool) or (call.tool, call.args_hash) in done:
            continue
        if call.ended == "unfit" and call.tool in tools_that_worked:
            continue
        lines[_what_went_wrong(call, registry)] += 1
    return [
        Problem((once if count == 1 else more).format(n=count), known) for ((once, more), known), count in lines.items()
    ]


def _what_went_wrong(call: Call, registry: ToolRegistry) -> tuple[Phrase, bool]:
    if call.ended in ("expired", "turned_down"):
        said = "Nobody approved" if call.ended == "expired" else "Turned down"
        once = f"{said}: {_plain(call.asked) or _named(call.tool, registry)}"
        return (once, f"{once} ({{n}} times)"), call.by_the_reader
    if call.ended == "not_allowed":
        once = f"Not allowed to use {_named(call.tool, registry)}"
        return (once, f"{once} ({{n}} times)"), False
    used = ToolCount(call.tool, call.risk, 1)
    if call.tool in SAVED_FILES:
        return _SAVE_FAILED, False
    phrase = _phrase(used, registry)
    looked = _only_looked(used, phrase, registry)
    if known := _FAILED.get(phrase):
        return known, looked
    if call.tool.startswith("local."):
        return ("A step on your computer failed", "{n} steps on your computer failed"), looked
    once = f"{_named(call.tool, registry)} didn't work"
    return (once, f"{once}, {{n}} times"), looked


def _nobody_said_what_it_does(used: ToolCount, registry: ToolRegistry) -> bool:
    """An MCP tool counts as "external-send" until an admin says otherwise (ADR 0012 §5): it may only have
    looked something up."""
    tool = registry.get(used.tool)
    return is_mcp_plugin(used.tool) and (tool.spec.risk if tool else used.risk) == "external-send"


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
        return _LOCAL.get(used.risk, _LOCAL_STEPS)
    if is_own_api(used.tool) and (tool := registry.get(used.tool)) and (plugin := registry.plugin(tool.plugin_id)):
        once, more = _OWN_API[tool.spec.name]
        return once.format(app=_plain(plugin.name)), more.format(app=_plain(plugin.name), n="{n}")
    return _by_title(used.tool, registry)


def _by_title(name: str, registry: ToolRegistry) -> Phrase:
    """Any other app's tool, by the name people see: Used “Create issue” in Linear."""
    once = f"Used {_named(name, registry)}"
    return once, f"{once}, {{n}} times"


def _named(name: str, registry: ToolRegistry) -> str:
    """“Create issue” in Linear."""
    tool = registry.get(name)
    title = tool.spec.title if tool else name.rsplit(".", 1)[-1].replace("_", " ").capitalize()
    plugin = registry.plugin(tool.plugin_id) if tool and not is_own_api(name) else None  # its titles say which app
    return f"“{_plain(title)}”" + (f" in {_plain(plugin.name)}" if plugin else "")


def _plain(name: str) -> str:
    """Without braces: it goes through `format`, and an MCP server may have written it."""
    return " ".join(name.replace("{", "").replace("}", "").split())[:MAX_TITLE]
