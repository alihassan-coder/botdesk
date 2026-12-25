"""Approval rules, "Always allow" (ADR 0026): a person's approval given in advance, for one bot.

A rule names a tool (`gmail.label`), or, for a command tool (`computer.run`), the words a command
starts with (`npm test`). It covers the account it was saved on: a call through another
connection isn't covered. Pure, no database: rows in, a rule (or None) out, so a table of cases can
test it.

The fixed limits (ADR 0004) hold whatever rules say:

- a rule only ever turns "ask" into "auto", never "deny";
- never for `credential`, `destructive` or `spend` tools;
- never for an app connected by its API (ADR 0060): one tool does whatever its path says, so a rule for it would
  cover everything that app can do;
- never for clicking, typing or choosing on websites: a rule names a tool, not a page or a button, so it
  would cover "Place order" too (ADR 0041 §3);
- a call that counts as `external-send` in a tainted run still asks (an `open` tool counts as
  `external-send` once its run read outside text, so `computer.run` does too);
- a command with a shell control character (`;`, `&&`, `|`, `$(…)`, a line break…) may run more
  than its first words say, so no command rule covers it;
- a rule's words are literal: none that bash would expand (`*`, `{a,b}`, `~`…) and no `NAME=value`
  first word;
- no rule starts with a command that runs whatever code it's given (`bash`, `python`, `env`,
  `find`, `xargs`…), and a `git` rule names its subcommand (`git -c` can run any program).
"""

import shlex
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from botdesk_plugin_sdk import RiskClass

from src.plugins.browser import BROWSER_PLUGIN_ID
from src.plugins.platform import PLATFORM_PLUGIN_ID
from src.plugins.registry import RegisteredTool
from src.runtime.policy import effective_risk
from src.services.own_api_tools import is_own_api

# Command tools: the argument that holds the shell command. A rule for one of them names the words
# its commands start with; "every command" is never a rule.
COMMAND_TOOLS: Mapping[str, str] = {"computer.run": "command", "computer.start_app": "command"}
# The declared risks a rule may cover. read and write-internal never ask unless taint makes them
# external-send, which a rule can't allow; spend, destructive and credential always ask.
RULE_RISKS: frozenset[RiskClass] = frozenset({"write-external", "external-send"})
# Plugins no rule covers: the Manager's tools act with someone's rights (ADR 0029), and a click on a website
# can be anything (ADR 0041 §3). Checked again whenever a rule is used, so an older one covers nothing.
NO_RULES: frozenset[str] = frozenset({PLATFORM_PLUGIN_ID, BROWSER_PLUGIN_ID})
# Characters that let a command do more than its words say: chain (; & |), redirect (< >), run
# another command ($ ` ( )), or start a new line. Any control character counts too.
SHELL_CONTROL = frozenset(";&|<>()$`")
# Characters bash expands in an unquoted word (globs, braces, ~, history, comments): shlex reads `'*'`
# and `*` as the same word, bash doesn't, so a rule's words may hold none of them.
EXPANDS = frozenset("*?[]{}~!#")
# Options that only change what a test or a build prints, or stop it from waiting (`plain`).
HARMLESS_OPTIONS = frozenset(
    {
        *("--", "-s", "--silent", "-q", "--quiet", "--verbose", "--color", "--no-color"),
        *("--watch=false", "--no-watch", "--run", "--ci", "--bail"),
    }
)
# Commands that run whatever code they're given: as a rule's first word, a rule would cover anything.
RUNS_ANYTHING = frozenset(
    {
        *("bash", "sh", "zsh", "dash", "ksh", "fish", "csh", "tcsh", "busybox"),
        *("env", "sudo", "su", "doas", "command", "builtin", "eval", "exec", "source"),
        *("xargs", "nohup", "time", "timeout", "nice", "ionice", "stdbuf", "watch", "setsid"),
        *("find", "awk", "gawk", "mawk", "sed", "ssh", "script"),
        *("python", "python3", "python2", "node", "nodejs", "deno", "bun", "perl", "ruby", "php", "lua"),
        *("npx", "pnpx", "bunx", "uvx", "pipx"),
    }
)
PREFIX_MAX_CHARS = 200
SUGGESTED_WORDS = 3  # a card suggests the command's first words, up to its first flag

# Why a rule can't be saved, in the web app's words.
NEVER: Mapping[RiskClass, str] = {
    "credential": "Actions that need a login can't be always allowed. Approve each one.",
    "destructive": "Actions that can't be undone can't be always allowed. Approve each one.",
    "spend": "Actions that spend money can't be always allowed. Approve each one.",
}
ONLY_WHEN_TAINTED = "This asks only because the bot read outside content, and that can't be always allowed."
ACTS_FOR_SOMEONE = "Here the bot acts with your rights, so this can't be always allowed. Approve each one."
BY_ITS_API = "What a bot changes in this app can't be always allowed: any change would be. Approve each one."
ON_WEBSITES = "Clicking and typing on websites can't be always allowed. Approve each one."
CHAINED = "Commands with ; & | < > $ ` ( ) or a line break can't be always allowed."
NEEDS_WORDS = "Say which commands to always allow: the words they start with, like npm test."
NOT_A_COMMAND = "Only commands are always allowed by the words they start with."
OPEN_QUOTE = "A quote in those words isn't closed."
TOO_LONG = f"Keep the words under {PREFIX_MAX_CHARS} characters."
EXPANDING = "Words with * ? [ ] { } ~ ! # can't be always allowed: the shell would read them as patterns."
ASSIGNMENT = "A command can't be always allowed by a setting like NAME=value at its start."
RUNS_CODE = "{word} runs whatever it's given, so it can't be always allowed. Approve each one."
GIT_SUBCOMMAND = "Say which git command to always allow, like git status."


class RuleRefused(ValueError):
    """The rule asked for can't be saved; the message says why."""


@dataclass(frozen=True)
class Kind:
    """One kind of action, as narrow as a rule can say it: a tool through one account, or a command
    tool's commands that start with these words. A rule allows one; trust is earned one at a time
    (`runtime.trust`)."""

    tool_name: str
    command_prefix: str | None  # the words, as `shlex.join` writes them; None for a whole tool
    connection_id: uuid.UUID | None  # the account it acts through (None: the tool has none)


@dataclass(frozen=True)
class RuleRow(Kind):
    """A saved rule, as the pipeline needs it. `earned`: it came from a promotion (ADR 0041), so it covers
    only `plain` commands; one a person ticked by hand covers what its card said, any options included."""

    id: uuid.UUID
    earned: bool = False


@dataclass(frozen=True)
class Offer:
    """What "Always allow" on an approval card would save: the whole tool, or (`command_prefix`)
    the commands that start with these words, suggested narrow. `still_asks_when_tainted`: in a
    run that read outside content this tool counts as sending something out, so it asks anyway."""

    command_prefix: str | None
    still_asks_when_tainted: bool


def _has_control(text: str) -> bool:
    return any(char in SHELL_CONTROL or ord(char) < 32 or ord(char) == 127 for char in text)


def command_words(command: str) -> tuple[str, ...] | None:
    """The words of a command as the shell splits them (quotes respected), or None when it has a
    shell control character or doesn't parse (an open quote)."""
    if _has_control(command):
        return None
    try:
        return tuple(shlex.split(command))
    except ValueError:
        return None


def _program(word: str) -> str:
    """A command's program without its path: `/usr/bin/python3` → `python3`."""
    return word.rsplit("/", 1)[-1]


def prefix_problem(words: tuple[str, ...]) -> str | None:
    """Why these words can't start a rule, or None when they can: they must be literal words, not
    start with a setting or a program that runs any code, and a `git` rule names its subcommand."""
    if not words or any(not word for word in words):
        return NEEDS_WORDS
    if any(char in EXPANDS for word in words for char in word):
        return EXPANDING
    if "=" in words[0]:
        return ASSIGNMENT
    program = _program(words[0])
    if program in RUNS_ANYTHING:
        return RUNS_CODE.format(word=program)
    if program == "git" and (len(words) < 2 or words[1].startswith("-")):
        return GIT_SUBCOMMAND
    return None


def _command(tool: RegisteredTool, args: Mapping[str, Any]) -> str | None:
    """A command tool's command, from its arguments."""
    arg = COMMAND_TOOLS.get(tool.name)
    value = args.get(arg) if arg else None
    return value if isinstance(value, str) else None


def takes_no_rules(plugin_id: str) -> bool:
    return plugin_id in NO_RULES or is_own_api(plugin_id)


def still_asks_when_tainted(tool: RegisteredTool) -> bool:
    tainted_risk = effective_risk(tool.spec.risk, egress=tool.spec.egress, tainted=True)
    return not may_allow(tool.spec.risk, tainted_risk, tainted=True)


def offer(tool: RegisteredTool, args: Mapping[str, Any]) -> Offer | None:
    """What a card for this call may offer to always allow, or None when no rule could cover it."""
    if tool.spec.risk not in RULE_RISKS or takes_no_rules(tool.plugin_id):
        return None
    if tool.name not in COMMAND_TOOLS:
        return Offer(command_prefix=None, still_asks_when_tainted=still_asks_when_tainted(tool))
    kind = kind_of(tool.name, args, None)
    if kind is None:
        return None
    return Offer(command_prefix=kind.command_prefix, still_asks_when_tainted=still_asks_when_tainted(tool))


def kind_of(tool_name: str, args: Mapping[str, Any], connection_id: uuid.UUID | None) -> Kind | None:
    """The kind of action a call is: its tool and account, and for a command tool its first words (up
    to three, never a flag). None for a command no rule could name."""
    command_arg = COMMAND_TOOLS.get(tool_name)
    if command_arg is None:
        return Kind(tool_name, None, connection_id)
    command = args.get(command_arg)
    words = command_words(command) if isinstance(command, str) else None
    suggested: list[str] = []
    for word in (words or ())[:SUGGESTED_WORDS]:
        if word.startswith("-"):
            break
        suggested.append(word)
    if not suggested or prefix_problem(tuple(suggested)) is not None:
        return None
    return Kind(tool_name, shlex.join(suggested), connection_id)


def saved_prefix(tool: RegisteredTool, args: Mapping[str, Any], command_prefix: str | None) -> str | None:
    """The rule to save while approving this call (`args`: what runs, after any edit): None for the
    whole tool, or the command's first words as `shlex.join` writes them. It must cover this call.
    Raises `RuleRefused` past the fixed limits."""
    if tool.plugin_id == PLATFORM_PLUGIN_ID:  # the Manager acts with someone's rights (ADR 0029)
        raise RuleRefused(ACTS_FOR_SOMEONE)
    if tool.plugin_id == BROWSER_PLUGIN_ID:
        raise RuleRefused(ON_WEBSITES)
    if is_own_api(tool.plugin_id):
        raise RuleRefused(BY_ITS_API)
    if tool.spec.risk in NEVER:
        raise RuleRefused(NEVER[tool.spec.risk])
    if tool.spec.risk not in RULE_RISKS:
        raise RuleRefused(ONLY_WHEN_TAINTED)
    if tool.name not in COMMAND_TOOLS:
        if command_prefix is not None and command_prefix.strip():
            raise RuleRefused(NOT_A_COMMAND)
        return None
    if command_prefix is None or not command_prefix.strip():
        raise RuleRefused(NEEDS_WORDS)
    if len(command_prefix) > PREFIX_MAX_CHARS:
        raise RuleRefused(TOO_LONG)
    command = _command(tool, args) or ""
    if _has_control(command_prefix) or _has_control(command):
        raise RuleRefused(CHAINED)
    wanted = command_words(command_prefix)
    if wanted is None or command_words(command) is None:
        raise RuleRefused(OPEN_QUOTE)
    if problem := prefix_problem(wanted):
        raise RuleRefused(problem)
    prefix = shlex.join(wanted)
    if not starts_with(command, prefix):
        raise RuleRefused(f"This command doesn't start with “{prefix}”.")
    return prefix


def starts_with(command: Any, prefix: str) -> bool:
    """`npm test` starts `npm test --watch`, never `npm testx` or `npm test; rm -rf ~`."""
    words = command_words(command) if isinstance(command, str) else None
    wanted = command_words(prefix)
    if not words or not wanted or prefix_problem(wanted) is not None:  # a rule saved before a limit was added
        return False
    return words[: len(wanted)] == wanted


def plain(tool_name: str, args: Mapping[str, Any]) -> bool:
    """Whether a command has no option but the ones known to be harmless: others may write a file
    (`--output=…`) or run any program (`--script-shell=…`), shortened spellings included, so they're never
    earned. True for every tool that isn't a command tool."""
    command_arg = COMMAND_TOOLS.get(tool_name)
    if command_arg is None:
        return True
    command = args.get(command_arg)
    words = command_words(command) if isinstance(command, str) else None
    return words is not None and all(word in HARMLESS_OPTIONS for word in words if word.startswith("-"))


def example_args(kind: Kind) -> dict[str, Any]:
    """Arguments the kind covers and no narrower than it: a command that is just its words."""
    command_arg = COMMAND_TOOLS.get(kind.tool_name)
    return {command_arg: kind.command_prefix} if command_arg else {}


def includes(kind: Kind, other: Kind) -> bool:
    """Whether everything `other` names is named by `kind` too: `npm` includes `npm test`."""
    return covers(kind, other.tool_name, example_args(other), other.connection_id)


def covers(rule: Kind, tool_name: str, args: Mapping[str, Any], connection_id: uuid.UUID | None) -> bool:
    """Whether the rule names this call: its tool, its account, and (for a command tool) the
    words its command starts with, whole words only."""
    if rule.tool_name != tool_name or rule.connection_id != connection_id:
        return False
    command_arg = COMMAND_TOOLS.get(tool_name)
    if command_arg is None:
        return rule.command_prefix is None
    return rule.command_prefix is not None and starts_with(args.get(command_arg), rule.command_prefix)


def may_allow(declared: RiskClass, risk: RiskClass, *, tainted: bool) -> bool:
    """Whether any rule may let a call through: `declared` is the tool's own risk, `risk` the one
    after taint rules (ADR 0004 §5)."""
    if declared not in RULE_RISKS:
        return False
    return risk == "write-external" or (risk == "external-send" and not tainted)


def matching(
    rules: Iterable[RuleRow],
    tool: RegisteredTool,
    args: Mapping[str, Any],
    *,
    risk: RiskClass,
    tainted: bool,
    connection_id: uuid.UUID | None,
) -> RuleRow | None:
    """The rule that lets this call run without asking, if one does and the limits allow it."""
    if takes_no_rules(tool.plugin_id) or not may_allow(tool.spec.risk, risk, tainted=tainted):
        return None
    is_plain = plain(tool.name, args)
    return next(
        (rule for rule in rules if covers(rule, tool.name, args, connection_id) and (is_plain or not rule.earned)),
        None,
    )
