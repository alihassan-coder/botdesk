"""Earned trust (ADR 0041 §3), the pure part: which approvals make a streak, when it's long enough, and
which kinds of action can't be earned however good the record is."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from botdesk_plugin_sdk import RISK_CLASSES

from src.models.approval import ApprovalStatus
from src.plugins.loader import installed_plugins
from src.plugins.registry import RegisteredTool, build_registry
from src.runtime import trust
from src.runtime.approval_rules import Kind, RuleRow, includes, kind_of, matching
from src.runtime.policy import effective_risk
from src.runtime.trust import Decision, Goal

REGISTRY = build_registry(["demo", "gmail"])
RUN, DRAFT, SEND = "computer.run", "demo.draft_email", "demo.send_email"
ALI, SARA = uuid.uuid4(), uuid.uuid4()
MONDAY = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
DRAFTS = Kind(DRAFT, None, None)
SENDS = Kind(SEND, None, None)
NPM_TEST = Kind(RUN, "npm test", None)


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
    """A command after reading outside text always asks (ADR 0026 §8): those approvals earn nothing, even
    mixed with ones that count, and a denial among them still starts the streak over."""

    def run(status: ApprovalStatus = "approved", *, tainted: bool = False) -> Decision:
        return decision(RUN, status, tainted=tainted, command="npm test")

    mixed = [run(tainted=tainted) for tainted in (False, True, True, False, True)]
    assert streak(NPM_TEST, mixed).approvals == 2
    assert streak(NPM_TEST, [*mixed, run("denied", tainted=True), run()]).approvals == 1
    assert streak(NPM_TEST, [run(tainted=True)] * 12).approvals == 0


def test_a_draft_after_reading_outside_text_counts() -> None:
    # A rule covers a reversible change in the person's own app in a tainted run too (ADR 0026 §8).
    assert streak(DRAFTS, [decision(tainted=True), decision(tainted=False)]).approvals == 2


def test_commands_are_kinds_by_their_first_words() -> None:
    given = [
        decision(RUN, command="npm test"),
        decision(RUN, command="npm test -- --watch=false"),
        decision(RUN, command="npm run build"),
        decision(RUN, command="npm testx"),
        decision(RUN, command="npm test && rm -rf ~"),
    ]
    assert streak(NPM_TEST, given).approvals == 2
    # What asks for a chained command isn't a kind any rule could name.
    assert kind_of(RUN, {"command": "npm test && rm -rf ~"}, None) is None
    assert kind_of(RUN, {"command": "npm test -- --watch=false"}, None) == NPM_TEST


def test_a_kind_includes_the_narrower_ones() -> None:
    npm = Kind(RUN, "npm", None)
    assert includes(npm, NPM_TEST)
    assert not includes(NPM_TEST, npm)
    assert not includes(Kind(RUN, "npm", uuid.uuid4()), NPM_TEST)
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
    # A reversible change in name only: a command can reach anything.
    assert tool(RUN).spec.risk == "write-external"
    assert full.for_tool(tool(RUN)) == full


def test_only_these_tools_can_be_earned() -> None:
    """Every shipped tool a bot may ask to use by itself. Adding one is a decision, not a default: a few
    harmless approvals must say something about the next call, and an earned one also works after the bot has
    read a hostile email, so it can't hide mail (archive, remove a label) or lose it. Nothing in the browser."""
    shipped = build_registry(sorted(installed_plugins()))
    assert {each.name for each in shipped.tools() if each.spec.earnable} == {
        "computer.run",  # only SAFE_COMMANDS
        "demo.draft_email",
        "gmail.add_labels",
        "gmail.create_draft",
    }


@pytest.mark.parametrize("command", ["npm test", "npm run build", "pnpm lint", "yarn run typecheck"])
def test_the_projects_own_checks_can_be_earned(command: str) -> None:
    kind = kind_of(RUN, {"command": command}, None)
    assert kind is not None and trust.earnable(tool(RUN), kind)


@pytest.mark.parametrize(
    "command",
    [
        "rm -f tmp.txt",  # its kind is every `rm`
        "curl -s https://acme.dev",
        "git push origin main",
        "git branch -D old",
        "npm publish",
        "npm install left-pad",
        "npm run deploy",
        "npm testx",
        "make test deploy",
        "./npm test",  # someone else's npm
        "docker ps",
        "go vet ./...",  # -vettool runs any program
        "go build ./cmd/app",  # so does -toolexec
        "git log",  # --output writes a file
        "pytest -q",
    ],
)
def test_ten_harmless_ones_say_nothing_about_the_next_of_these(command: str) -> None:
    kind = kind_of(RUN, {"command": command}, None)
    assert kind is not None
    given = [decision(RUN, day=day, command=command) for day in range(12)]
    assert not trust.earnable(tool(RUN), kind)
    assert streak(kind, given) == trust.Streak()
    assert trust.always_asks(tool(RUN), kind, given) == "not-earned"


@pytest.mark.parametrize(
    "command",
    [
        "npm test --script-shell=/tmp/run.sh",
        "npm test --script-sh /tmp/run.sh",  # npm takes shortened names
        "npm test -- --config=evil.js",
        "npm test -- -r ./evil.js",
        "npm run build --prefix /etc",
        "npm run lint -- --output-file=/etc/hosts",
    ],
)
def test_an_option_that_could_write_or_run_something_isnt_the_safe_command(command: str) -> None:
    """It earns nothing, and what was earned doesn't cover it. A rule a person ticked by hand still does."""
    kind = kind_of(RUN, {"command": command}, None)
    assert kind is not None and trust.earnable(tool(RUN), kind)
    assert streak(kind, [decision(RUN, command=command)] * 12).approvals == 0
    plain = decision(RUN, command=kind.command_prefix)
    assert streak(kind, [plain, plain]).approvals == 2
    assert streak(kind, [plain, plain, decision(RUN, "denied", command=command)]).approvals == 0  # still a denial

    def covered(*, earned: bool) -> bool:
        rule = RuleRow(kind.tool_name, kind.command_prefix, None, uuid.uuid4(), earned)
        args = {"command": command}
        return matching([rule], tool(RUN), args, risk="write-external", tainted=False, connection_id=None) is not None

    assert (covered(earned=True), covered(earned=False)) == (False, True)


@pytest.mark.parametrize("name", ["browser.click", "browser.type", "browser.choose"])
def test_clicks_on_websites_are_never_earned(name: str) -> None:
    """Five clicks on "Next" say nothing about "Place order"."""
    clicks = Kind(name, None, None)
    given = [decision(name, day=day) for day in range(12)]
    assert streak(clicks, given) == trust.Streak()
    assert trust.always_asks(tool(name), clicks, given) == "websites"


def test_what_always_asks_and_why() -> None:
    outside = [decision(SEND, tainted=True), decision(SEND, tainted=True)]
    assert trust.always_asks(tool(SEND), SENDS, outside) == "outside"
    assert trust.always_asks(tool(SEND), SENDS, [*outside, decision(SEND)]) == "not-earned"
    assert trust.always_asks(tool(DRAFT), DRAFTS, [decision(tainted=True)]) is None
    in_a_mix = [decision(RUN, tainted=tainted, command="npm test") for tainted in (True, False)]
    assert trust.always_asks(tool(RUN), NPM_TEST, in_a_mix) is None
    assert trust.always_asks(tool(RUN), NPM_TEST, in_a_mix[:1]) == "outside"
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
                assert each.plugin_id not in ("platform", "browser")
    assert "spend" in RISK_CLASSES
