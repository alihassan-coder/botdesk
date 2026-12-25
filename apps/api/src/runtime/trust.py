"""Earned trust (ADR 0041 §3): how far a bot has come with one kind of action, from what people
decided about it. Pure, no database: decisions in, a streak out, so a table of cases can test it.

A kind of action is exactly what one approval rule can say (`approval_rules.Kind`), so a promotion
never means more than the rule it saves. Only tools that say so can be earned (`ToolSpec.earnable`), and
only the commands in `SAFE_COMMANDS`, without options that could write or run something else
(`approval_rules.plain`). An earned label or draft also works after the run has read outside text, so what a
hostile email could make of it matters: the action can't hide, lose or send anything. Five clicks say
nothing about "Place order". Anything else a person may still always allow by hand.

Only an approval that a rule could have covered counts: one given in a run that had read outside text says
nothing about a kind that asks there anyway (ADR 0026 §8), so a bot never makes progress towards something
it can't be given.

A label or a draft in a person's own app is undone with a click, so half the approvals and days are
enough; a command takes the full number. Different days matter because ten clicks in one minute aren't ten
decisions.
"""

import shlex
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, cast

from botdesk_plugin_sdk import RiskClass

from src.models.approval import ApprovalStatus
from src.plugins.browser import BROWSER_PLUGIN_ID
from src.plugins.platform import PLATFORM_PLUGIN_ID
from src.plugins.registry import RegisteredTool
from src.runtime import approval_rules
from src.runtime.approval_rules import Kind
from src.services.own_api_tools import is_own_api

# Why a kind of action always asks, whatever its record: a fixed limit (ADR 0004, 0026), "not-earned" for one
# that only a person can allow, by hand, or "never" when a person said so.
AlwaysAsks = Literal[
    "spend", "destructive", "credential", "acts-for-you", "websites", "own-api", "outside", "not-earned", "never"
]

_SCRIPTS = ("test", "lint", "typecheck", "format", "build")
# Commands a bot can earn: the project's own scripts that test, check or build it, on the bot's own computer.
# Never one that installs, deletes, publishes, pushes or deploys. Checkers run directly (`pytest`, `go vet`)
# aren't here: too many of their options write files or run any program. Looking (`ls`, `git log`) needs no
# earning: `computer.inspect` does it without asking.
SAFE_COMMANDS: frozenset[tuple[str, ...]] = frozenset(
    {
        *((manager, script) for manager in ("npm", "pnpm", "yarn") for script in _SCRIPTS),
        *((manager, "run", script) for manager in ("npm", "pnpm", "yarn") for script in _SCRIPTS),
    }
)


@dataclass(frozen=True)
class Decision:
    """One approval that isn't waiting any more, as trust reads it."""

    approval_id: uuid.UUID
    thread_id: uuid.UUID
    tool_name: str
    args: Mapping[str, Any]  # what the bot asked for, before any edit
    connection_id: uuid.UUID | None
    status: ApprovalStatus
    risk: RiskClass  # after taint rules
    tainted: bool
    decided_by: uuid.UUID | None
    decided_at: datetime
    note: str | None = None

    def is_a(self, kind: Kind) -> bool:
        return approval_rules.covers(kind, self.tool_name, self.args, self.connection_id)


@dataclass(frozen=True)
class Streak:
    """Approvals in a row without a change, that a rule could have covered."""

    approvals: int = 0
    days: int = 0  # different days (UTC) they were given on
    approved_by: frozenset[uuid.UUID | None] = frozenset()

    @property
    def one_person(self) -> uuid.UUID | None:
        """Who gave every one of them, when it was one person."""
        return next(iter(self.approved_by)) if len(self.approved_by) == 1 else None


@dataclass(frozen=True)
class Goal:
    """What a kind of action takes before the bot may ask to do it by itself. 0 approvals: it never asks."""

    approvals: int
    days: int

    def reached(self, streak: Streak) -> bool:
        return 0 < self.approvals <= streak.approvals and streak.days >= self.days

    def for_tool(self, tool: RegisteredTool) -> "Goal":
        """Half (rounded up) for a reversible change at a fixed address; the full number otherwise."""
        if tool.spec.risk == "write-external" and tool.spec.egress == "fixed":
            return Goal(approvals=-(-self.approvals // 2), days=-(-self.days // 2))
        return self


def earnable(tool: RegisteredTool, kind: Kind) -> bool:
    """Whether a bot may ever ask to do this by itself."""
    if not tool.spec.earnable or tool.spec.risk != "write-external":
        return False
    if tool.name not in approval_rules.COMMAND_TOOLS:
        return True
    words = tuple(shlex.split(kind.command_prefix or ""))
    return any(words[: len(safe)] == safe for safe in SAFE_COMMANDS)


def counts(tool: RegisteredTool, risk: str, *, tainted: bool) -> bool:
    """Whether a rule could have let this call through without asking: only then does its approval
    count towards one."""
    if approval_rules.takes_no_rules(tool.plugin_id):
        return False
    return approval_rules.may_allow(tool.spec.risk, cast("RiskClass", risk), tainted=tainted)


def streak(tool: RegisteredTool, kind: Kind, decisions: Iterable[Decision], *, since: datetime | None) -> Streak:
    """The kind's current streak, always empty for one that can't be earned. `decisions`: newest first. An
    edit or a denial ends it, in whatever run it happened; an expired one says nothing, since nobody
    decided. `since`: it started over then."""
    if not earnable(tool, kind):
        return Streak()
    given: list[Decision] = []
    for decision in decisions:
        if since is not None and decision.decided_at <= since:
            break
        if decision.status == "expired" or not decision.is_a(kind):
            continue
        if decision.status != "approved":
            break
        if counts(tool, decision.risk, tainted=decision.tainted) and approval_rules.plain(
            kind.tool_name, decision.args
        ):
            given.append(decision)
    return Streak(
        approvals=len(given),
        days=len({decision.decided_at.astimezone(UTC).date() for decision in given}),
        approved_by=frozenset(decision.decided_by for decision in given),
    )


def always_asks(tool: RegisteredTool, kind: Kind, decisions: Sequence[Decision]) -> AlwaysAsks | None:
    """Why this kind can't be earned, or None when it can. "outside": every one of its calls so far came
    after outside text, where a rule wouldn't have helped."""
    if tool.plugin_id == PLATFORM_PLUGIN_ID:
        return "acts-for-you"
    if tool.plugin_id == BROWSER_PLUGIN_ID:
        return "websites"
    if is_own_api(tool.plugin_id) and tool.spec.risk != "destructive":
        return "own-api"
    if tool.spec.risk in ("spend", "destructive", "credential"):
        return tool.spec.risk
    asked = [decision for decision in decisions if decision.is_a(kind)]
    if tool.spec.risk not in approval_rules.RULE_RISKS or (
        asked and not any(counts(tool, decision.risk, tainted=decision.tainted) for decision in asked)
    ):
        return "outside"
    return None if earnable(tool, kind) else "not-earned"
