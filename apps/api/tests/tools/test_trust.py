"""Earned trust (ADR 0041 §3), the pure part: which approvals make a streak, when it's long enough, and
which kinds of action can't be earned however good the record is."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from src.models.approval import ApprovalStatus
from src.plugins.registry import RegisteredTool, build_registry
from src.runtime import trust
from src.runtime.approval_rules import Kind, includes, kind_of
from src.runtime.policy import RISK_CLASSES, effective_risk
from src.runtime.trust import Decision, Goal

REGISTRY = build_registry(["demo"])
RUN, DRAFT, SEND = "computer.run", "demo.draft_email", "demo.send_email"
ALI, SARA = uuid.uuid4(), uuid.uuid4()
MONDAY = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
DRAFTS = Kind(DRAFT, None, None)
SENDS = Kind(SEND, None, None)


def tool(name: str) -> RegisteredTool:
    found = REGISTRY.get(name)
    assert found is not None
    return found


def decision(
    name: str = DRAFT,
    status: ApprovalStatus = "approved",
    *,
    day: int = 0,
    tainted: bool = False,
    by: uuid.UUID = ALI,
    connection_id: uuid.UUID | None = None,
    **args: Any,
) -> Decision:
    spec = tool(name).spec
    return Decision(
        approval_id=uuid.uuid4(),
        thread_id=uuid.uuid4(),
        tool_name=name,
        args=args,
        connection_id=connection_id,
        status=status,
        risk=effective_risk(spec.risk, egress=spec.egress, tainted=tainted),
        tainted=tainted,
        decided_by=by,
        decided_at=MONDAY + timedelta(days=day),
    )


def streak(kind: Kind, oldest_first: list[Decision], since: datetime | None = None) -> trust.Streak:
    return trust.streak(tool(kind.tool_name), kind, list(reversed(oldest_first)), since=since)


def test_approvals_without_a_change_make_a_streak_on_the_days_they_were_given() -> None:
    found = streak(DRAFTS, [decision(day=0), decision(day=0), decision(day=2)])
    assert (found.approvals, found.days, found.one_person) == (3, 2, ALI)


@pytest.mark.parametrize("wrong", ["edited", "denied"])
def test_a_change_or_a_denial_starts_it_over(wrong: ApprovalStatus) -> None:
    assert streak(DRAFTS, [decision(), decision(), decision(status=wrong), decision()]).approvals == 1


def test_an_expired_one_says_nothing() -> None:
    assert streak(DRAFTS, [decision(), decision(status="expired"), decision()]).approvals == 2


def test_only_the_same_tool_through_the_same_account_counts() -> None:
    alis, saras = uuid.uuid4(), uuid.uuid4()
    given = [
        decision(connection_id=alis),
        decision(connection_id=saras),
        decision(),
        decision(SEND, connection_id=alis),
    ]
    assert streak(Kind(DRAFT, None, alis), given).approvals == 1


def test_a_streak_several_people_gave_belongs_to_no_one_person() -> None:
    found = streak(DRAFTS, [decision(by=ALI), decision(by=SARA)])
    assert (found.approvals, found.one_person) == (2, None)


def test_it_counts_only_after_it_last_started_over() -> None:
    given = [decision(day=0), decision(day=1), decision(day=2)]
    assert streak(DRAFTS, given, since=MONDAY + timedelta(days=1)).approvals == 1


def test_only_approvals_a_rule_could_have_covered_count() -> None:
    """Sending after reading outside text always asks (ADR 0026 §8): those approvals earn nothing, even
    mixed with ones that count, and a denial among them still starts the streak over."""
    mixed = [decision(SEND, tainted=tainted) for tainted in (False, True, True, False, True)]
    assert streak(SENDS, mixed).approvals == 2
    assert streak(SENDS, [*mixed, decision(SEND, "denied", tainted=True), decision(SEND)]).approvals == 1
    assert streak(SENDS, [decision(SEND, tainted=True)] * 12).approvals == 0


def test_a_draft_after_reading_outside_text_counts() -> None:
    # A rule covers a reversible change in the person's own app in a tainted run too (ADR 0026 §8).
    assert streak(DRAFTS, [decision(tainted=True), decision(tainted=False)]).approvals == 2


def test_commands_are_kinds_by_their_first_words() -> None:
    npm_test = Kind(RUN, "npm test", None)
    given = [
        decision(RUN, command="npm test"),
        decision(RUN, command="npm test -- --watch=false"),
        decision(RUN, command="npm run build"),
        decision(RUN, command="npm testx"),
        decision(RUN, command="npm test && rm -rf ~"),
    ]
    assert streak(npm_test, given).approvals == 2
    # What asks for a chained command isn't a kind any rule could name.
    assert kind_of(RUN, {"command": "npm test && rm -rf ~"}, None) is None
    assert kind_of(RUN, {"command": "npm test -- --watch=false"}, None) == npm_test


def test_a_kind_includes_the_narrower_ones() -> None:
    npm, npm_test = Kind(RUN, "npm", None), Kind(RUN, "npm test", None)
    assert includes(npm, npm_test)
    assert not includes(npm_test, npm)
    assert not includes(Kind(RUN, "npm", uuid.uuid4()), npm_test)
    assert includes(DRAFTS, DRAFTS)
    assert not includes(DRAFTS, SENDS)


@pytest.mark.parametrize(
    ("approvals", "days", "reached"),
    [(10, 3, True), (12, 5, True), (9, 3, False), (10, 2, False), (0, 0, False)],
)
def test_the_goal_needs_enough_approvals_on_enough_days(approvals: int, days: int, reached: bool) -> None:
    assert Goal(approvals=10, days=3).reached(trust.Streak(approvals=approvals, days=days)) is reached


def test_no_goal_is_ever_reached_when_promotions_are_off() -> None:
    assert not Goal(approvals=0, days=1).reached(trust.Streak(approvals=50, days=50))


def test_a_change_thats_easy_to_put_right_is_earned_sooner() -> None:
    full = Goal(approvals=10, days=3)
    assert full.for_tool(tool(DRAFT)) == Goal(approvals=5, days=2)
    assert full.for_tool(tool(SEND)) == full
    # A reversible change in name only: a command can reach anything.
    assert tool(RUN).spec.risk == "write-external"
    assert full.for_tool(tool(RUN)) == full


def test_what_always_asks_and_why() -> None:
    outside = [decision(SEND, tainted=True), decision(SEND, tainted=True)]
    assert trust.always_asks(tool(SEND), SENDS, outside) == "outside"
    assert trust.always_asks(tool(SEND), SENDS, [*outside, decision(SEND)]) is None  # a mix can be earned
    assert trust.always_asks(tool(SEND), SENDS, []) is None
    assert trust.always_asks(tool(DRAFT), DRAFTS, [decision(tainted=True)]) is None
    assert trust.always_asks(tool("files.delete"), Kind("files.delete", None, None), []) == "destructive"
    assert trust.always_asks(tool("platform.create_bot"), Kind("platform.create_bot", None, None), []) == "acts-for-you"


def test_nothing_past_the_fixed_limits_ever_counts() -> None:
    """Whatever a tool's risk, an approval counts exactly when a rule would have let the call through."""
    for each in REGISTRY.tools():
        for tainted in (False, True):
            risk = effective_risk(each.spec.risk, egress=each.spec.egress, tainted=tainted)
            if trust.counts(each, risk, tainted=tainted):
                assert each.spec.risk in ("write-external", "external-send"), each.name
                assert not (tainted and risk == "external-send"), each.name
                assert each.plugin_id != "platform"
    assert "spend" in RISK_CLASSES
