"""Earned trust (ADR 0041 §3): how far a bot has come with one kind of action, from what people
decided about it. Pure, no database: decisions in, a streak out, so a table of cases can test it.

A kind of action is exactly what one approval rule can say (`approval_rules.Kind`), so a promotion
never means more than the rule it saves. Only an approval that a rule could have covered counts:
one given in a run that had read outside text says nothing about a kind that asks there anyway
(ADR 0026 §8), so a bot never makes progress towards something it can't be given.

The bar is lower for changes that are easy to put right. A label or a draft in a person's own app
is undone with a click, so half the approvals and days are enough; a command or a message that
leaves takes the full number. Different days matter because ten clicks in one minute aren't ten
decisions.
"""

import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, cast

from botdesk_plugin_sdk import RiskClass

from src.models.approval import ApprovalStatus
from src.plugins.platform import PLATFORM_PLUGIN_ID
from src.plugins.registry import RegisteredTool
from src.runtime import approval_rules
from src.runtime.approval_rules import Kind

# Why a kind of action always asks, whatever its record: a fixed limit (ADR 0004, 0026), or "never"
# when a person said so.
AlwaysAsks = Literal["spend", "destructive", "credential", "acts-for-you", "outside", "never"]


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


def counts(tool: RegisteredTool, risk: str, *, tainted: bool) -> bool:
    """Whether a rule could have let this call through without asking: only then does its approval
    count towards one."""
    if tool.plugin_id == PLATFORM_PLUGIN_ID:  # the Manager acts with someone's rights (ADR 0029)
        return False
    return approval_rules.may_allow(tool.spec.risk, cast("RiskClass", risk), tainted=tainted)


def streak(tool: RegisteredTool, kind: Kind, decisions: Iterable[Decision], *, since: datetime | None) -> Streak:
    """The kind's current streak. `decisions`: newest first. An edit or a denial ends it, in whatever
    run it happened; an expired one says nothing, since nobody decided. `since`: it started over then."""
    given: list[Decision] = []
    for decision in decisions:
        if since is not None and decision.decided_at <= since:
            break
        if decision.status == "expired" or not decision.is_a(kind):
            continue
        if decision.status != "approved":
            break
        if counts(tool, decision.risk, tainted=decision.tainted):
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
    if tool.spec.risk in ("spend", "destructive", "credential"):
        return tool.spec.risk
    asked = [decision for decision in decisions if decision.is_a(kind)]
    if tool.spec.risk not in approval_rules.RULE_RISKS or (
        asked and not any(counts(tool, decision.risk, tainted=decision.tainted) for decision in asked)
    ):
        return "outside"
    return None
