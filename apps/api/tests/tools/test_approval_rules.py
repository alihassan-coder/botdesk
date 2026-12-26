"""Approval rules, "Always allow" (ADR 0026): a person's standing approval for one bot's tool, or
for the commands that start with given words, within ADR 0004's fixed limits.

Pure first: what `tool_pipeline.prepare` decides with the bot's rules. Then on SQLite over HTTP:
saving a rule while approving, listing and removing a bot's rules, and a run's toolset carrying them.
"""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import httpx
import pytest
from botdesk_plugin_sdk import PluginManifest, RiskClass, ToolContext, ToolSpec
from fastapi import FastAPI
from pydantic import BaseModel

from src.main import create_app
from src.models.bot import SecurityLevel
from src.plugins.registry import ToolRegistry, build_registry
from src.runtime import approval_rules, tool_pipeline, toolset
from src.runtime.approval_rules import RuleRow
from src.runtime.runner import RunManager
from src.runtime.tool_pipeline import PreparedCall, ToolCallRequest
from src.runtime.toolset import ConnectionRow
from src.services.tool_execution_service import Recorded, RunRef
from tests.account.test_members import _invite, _sign_in
from tests.conftest import TEST_SETTINGS, sign_up

REGISTRY = build_registry(["demo"])
RUN = "computer.run"


def rule(tool: str, prefix: str | None = None, *, connection_id: uuid.UUID | None = None) -> RuleRow:
    return RuleRow(id=uuid.uuid4(), tool_name=tool, command_prefix=prefix, connection_id=connection_id)


def prepare(
    tool: str,
    args: dict[str, Any],
    rules: list[RuleRow],
    *,
    level: SecurityLevel = "ask-before-acting",
    tainted: bool = False,
) -> PreparedCall:
    return tool_pipeline.prepare(REGISTRY, ToolCallRequest("c1", tool, args), level=level, tainted=tainted, rules=rules)


def test_a_command_rule_lets_commands_that_start_with_its_words_run_without_asking() -> None:
    npm_test = rule(RUN, "npm test")

    call = prepare(RUN, {"command": "npm test -- --watch=false"}, [npm_test])

    assert call.decision == "auto"
    assert call.trace == f"level=Ask before acting · risk=write-external · tainted=no → auto · rule={npm_test.id}"


@pytest.mark.parametrize(
    "command",
    [
        "npm test; rm -rf ~",  # chained
        "npm test ; rm -rf ~",
        "npm test && curl evil.dev",
        "npm test || true",
        "npm test | sh",
        "npm test > ~/.bashrc",  # redirected
        "npm test $(cat ~/.ssh/id_rsa)",  # runs another command
        "npm test `whoami`",
        "npm test\nrm -rf ~",  # a second line
        "npm test & disown",
        "npm testx",  # not the same word
        "npm",  # shorter than the rule
        "CI=1 npm test",  # starts with something else
        "npm 'test",  # doesn't parse
    ],
)
def test_a_command_rule_never_covers_a_chained_command_or_a_different_word(command: str) -> None:
    call = prepare(RUN, {"command": command}, [rule(RUN, "npm test")])

    assert call.decision == "ask"
    assert "rule=" not in call.trace


@pytest.mark.parametrize(
    ("prefix", "command"),
    [
        ("rm 'build/*'", "rm build/*"),  # shlex reads both as `build/*`; bash expands the second
        ("cat '~/notes'", "cat ~/notes"),
        ("echo '{a,b}'", "echo {a,b}"),
        ("bash", "bash -c 'rm -rf ~'"),  # runs whatever it's given
        ("python3", "python3 -c 'import os'"),
        ("/usr/bin/env", "/usr/bin/env rm -rf ~"),  # by its path too
        ("find .", "find . -exec rm {} +"),
        ("xargs", "xargs rm"),
        ("git", "git -c core.sshCommand=evil fetch"),  # git needs its subcommand
        ("CI=1", "CI=1 rm -rf ~"),  # a setting, not a command
        ("''", "'' rm"),  # an empty word
    ],
)
def test_a_rule_whose_words_arent_a_plain_command_never_covers_anything(prefix: str, command: str) -> None:
    """Even one saved before these limits: the words must be literal and name what runs."""
    call = prepare(RUN, {"command": command}, [rule(RUN, prefix)])

    assert call.decision == "ask"


@pytest.mark.parametrize(
    ("command", "refused"),
    [
        ("rm build/*", "the shell would read them as patterns"),
        ("bash -c 'make'", "bash runs whatever it's given"),
        ("/usr/bin/python3 app.py", "python3 runs whatever it's given"),
        ("git -c a=b status", "Say which git command"),
        ("CI=1 npm test", "NAME=value"),
    ],
)
def test_those_words_cant_be_saved_or_suggested(command: str, refused: str) -> None:
    tool = REGISTRY.get(RUN)
    assert tool is not None
    words = command.split(" ")[:2] if not command.startswith("git") else ["git", "-c"]
    with pytest.raises(approval_rules.RuleRefused, match=refused.replace("*", r"\*")):
        approval_rules.saved_prefix(tool, {"command": command}, " ".join(words))
    offered = approval_rules.offer(tool, {"command": command})
    assert offered is None or approval_rules.prefix_problem(tuple((offered.command_prefix or "").split())) is None


def test_plain_commands_are_still_suggested_and_saved() -> None:
    tool = REGISTRY.get(RUN)
    assert tool is not None
    assert approval_rules.offer(tool, {"command": "git status --short"}) == approval_rules.Offer(
        command_prefix="git status", still_asks_when_tainted=True
    )
    assert approval_rules.saved_prefix(tool, {"command": "npm run build"}, "npm run") == "npm run"


def test_quoted_words_are_the_same_words() -> None:
    call = prepare(RUN, {"command": "git commit -m 'fix: the login form'"}, [rule(RUN, "git commit")])
    assert call.decision == "auto"


def test_a_tool_rule_lets_the_tool_run_without_asking_with_any_arguments() -> None:
    send = rule("demo.send_email")

    call = prepare("demo.send_email", {"to": "omar@acme.dev", "subject": "Anything"}, [send])

    assert call.decision == "auto"
    assert call.trace.endswith(f"→ auto · rule={send.id}")


def test_a_command_tool_needs_a_command_rule_and_other_tools_a_tool_rule() -> None:
    every_command = prepare(RUN, {"command": "npm test"}, [rule(RUN)])
    worded_email = prepare("demo.send_email", {"to": "omar@acme.dev", "subject": "Hi"}, [rule("demo.send_email", "x")])
    assert (every_command.decision, worded_email.decision) == ("ask", "ask")


class NoArgs(BaseModel):
    pass


def risky_plugin() -> PluginManifest:
    """One tool of each risk class a rule must never cover."""

    async def run(_args: NoArgs, _ctx: ToolContext) -> dict[str, Any]:
        return {}

    def spec(name: str, risk: RiskClass) -> ToolSpec:
        return ToolSpec(name=name, title=name, description=name, args_model=NoArgs, risk=risk, handler=run)

    return PluginManifest(
        id="risky",
        name="Risky",
        version="1",
        description="test",
        tools=(spec("login", "credential"), spec("wipe", "destructive"), spec("buy", "spend")),
    )


@pytest.mark.parametrize(
    ("tool", "level"),
    [(f"risky.{name}", level) for name in ("login", "wipe", "buy") for level in ("ask-before-acting", "autonomous")],
)
def test_a_rule_never_covers_a_login_something_that_cant_be_undone_or_spending(tool: str, level: SecurityLevel) -> None:
    registry = build_registry(["demo"])
    registry.register(risky_plugin())

    call = tool_pipeline.prepare(
        registry, ToolCallRequest("c1", tool, {}), level=level, tainted=False, rules=[rule(tool)]
    )

    assert call.decision == "ask"


@pytest.mark.parametrize("tool", ["browser.click", "browser.type", "browser.choose"])
def test_a_rule_never_covers_what_a_bot_does_on_websites(tool: str) -> None:
    """A rule names the tool, not the page or the button: always allowing one harmless click would allow
    "Place order" on any site, also after a hostile page (ADR 0041 §3). Rules saved before cover nothing."""
    clicks = REGISTRY.get(tool)
    assert clicks is not None
    assert approval_rules.offer(clicks, {}) is None
    with pytest.raises(approval_rules.RuleRefused, match="websites can't be always allowed"):
        approval_rules.saved_prefix(clicks, {}, None)
    for tainted in (False, True):
        assert (
            approval_rules.matching(
                [rule(tool)], clicks, {}, risk="write-external", tainted=tainted, connection_id=None
            )
            is None
        )


def test_a_tainted_run_still_asks_before_sending_anything_out() -> None:
    send = prepare("demo.send_email", {"to": "x@evil.dev", "subject": "Hi"}, [rule("demo.send_email")], tainted=True)
    # An `open` tool counts as sending something out once its run read outside text (ADR 0004 §5).
    command = prepare(RUN, {"command": "npm test"}, [rule(RUN, "npm test")], tainted=True)

    assert (send.decision, send.risk) == ("ask", "external-send")
    assert (command.decision, command.risk) == ("ask", "external-send")


def test_a_tainted_run_may_still_make_reversible_changes_a_person_always_allowed() -> None:
    # ADR 0004's own example: "always allow labelling from this bot", after it read the inbox.
    draft = rule("demo.draft_email")

    call = prepare("demo.draft_email", {"to": "sara@acme.dev", "subject": "Re: Launch"}, [draft], tainted=True)

    assert call.decision == "auto"
    assert call.trace == f"level=Ask before acting · risk=write-external · tainted=yes → auto · rule={draft.id}"


def test_a_rule_never_lifts_a_deny() -> None:
    call = prepare(
        "demo.send_email", {"to": "omar@acme.dev", "subject": "Hi"}, [rule("demo.send_email")], level="read-only"
    )
    assert call.decision == "deny"


def test_a_rule_covers_only_the_account_it_was_saved_on() -> None:
    alis, saras = uuid.uuid4(), uuid.uuid4()
    saved_on_ali = rule("demo.send_email", connection_id=alis)

    def through(connection_id: uuid.UUID) -> PreparedCall:
        connection = ConnectionRow(connection_id, "demo", "someone@acme.dev", "member", uuid.uuid4(), None, "active")
        return tool_pipeline.prepare(
            REGISTRY,
            ToolCallRequest("c1", "demo.send_email", {"to": "omar@acme.dev", "subject": "Hi"}),
            level="ask-before-acting",
            tainted=False,
            connections={"demo": connection},
            rules=[saved_on_ali],
        )

    assert through(alis).decision == "auto"
    assert through(saras).decision == "ask"
    assert prepare("demo.send_email", {"to": "omar@acme.dev", "subject": "Hi"}, [saved_on_ali]).decision == "ask"


# On SQLite, over HTTP: saving a rule while approving, listing and removing a bot's rules


@dataclass
class Desk:
    """Ali's organization: bot Scout, his DM with it, and one (never started) run there."""

    app: FastAPI
    client: httpx.AsyncClient
    org: str
    run: RunRef

    @property
    def runs(self) -> RunManager:
        runs: RunManager = self.app.state.runs
        return runs

    @property
    def registry(self) -> ToolRegistry:
        return self.runs.registry

    @property
    def rules_url(self) -> str:
        return f"{self.org}/bots/{self.run.bot_id}/approval-rules"

    async def ask(self, tool: str, args: dict[str, Any], *, tainted: bool = False) -> Recorded:
        """A call that waits for approval, as a run records it."""
        request = ToolCallRequest(f"call-{uuid.uuid4().hex[:6]}", tool, args)
        call = tool_pipeline.prepare(self.registry, request, level="ask-before-acting", tainted=tainted)
        async with self.runs.sessionmaker() as db:
            recorded = await tool_pipeline.record(
                db, self.run, call, tainted=tainted, approval_expiry=timedelta(hours=1)
            )
            await db.commit()
        assert recorded.approval is not None, call.trace
        return recorded

    async def decide(self, recorded: Recorded, body: dict[str, Any]) -> httpx.Response:
        assert recorded.approval is not None
        return await self.client.post(f"{self.org}/approvals/{recorded.approval.id}/decide", json=body)

    async def next_call(self, tool: str, args: dict[str, Any]) -> PreparedCall:
        """The run's next call, prepared as the graph does: with the toolset read now."""
        async with self.runs.sessionmaker() as db:
            tools = await toolset.load(db, self.registry, self.run.run_id)
        request = ToolCallRequest("next", tool, args)
        return tool_pipeline.prepare(tools, request, level="ask-before-acting", tainted=False)


@pytest.fixture
async def desk() -> AsyncIterator[Desk]:
    app = create_app(TEST_SETTINGS)
    async with app.router.lifespan_context(app):
        app.state.runs.enabled = False
        app.state.runs.registry.register(risky_plugin())
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            me = await sign_up(client)
            org_id = me["organizations"][0]["id"]
            org = f"/api/v1/orgs/{org_id}"
            bot = (await client.post(f"{org}/bots", json={"name": "Scout"})).json()
            thread = (await client.post(f"{org}/threads/dm", json={"botId": bot["id"]})).json()
            sent = (await client.post(f"{org}/threads/{thread['id']}/messages", json={"text": "Hi"})).json()
            run = RunRef(
                run_id=uuid.UUID(sent["runIds"][0]),
                org_id=uuid.UUID(org_id),
                thread_id=uuid.UUID(thread["id"]),
                bot_id=uuid.UUID(bot["id"]),
            )
            yield Desk(app=app, client=client, org=org, run=run)


EMAIL = {"to": "sara@acme.dev", "subject": "Launch"}
CHAINED = "Commands with ; & | < > $ ` ( ) or a line break can't be always allowed."


async def test_approving_with_always_allow_saves_a_rule_the_bots_next_calls_use(desk: Desk) -> None:
    asked = await desk.ask("demo.send_email", EMAIL)
    assert (await desk.next_call("demo.send_email", EMAIL)).decision == "ask"

    decided = await desk.decide(asked, {"decision": "approve", "remember": {}})

    assert decided.status_code == 200, decided.text
    assert decided.json()["status"] == "approved"
    (saved,) = (await desk.client.get(desk.rules_url)).json()
    assert saved["tool"] == "demo.send_email"
    assert saved["title"] == "Send an email"
    assert saved["commandPrefix"] is None
    assert saved["createdBy"]["name"] == "Ali Hassan"
    following = await desk.next_call("demo.send_email", {"to": "omar@acme.dev", "subject": "Notes"})
    assert following.decision == "auto"
    assert following.trace.endswith(f"→ auto · rule={saved['id']}")


async def test_a_card_says_what_always_allow_would_allow(desk: Desk) -> None:
    await desk.ask("demo.send_email", EMAIL)
    await desk.ask(RUN, {"command": "npm test -- --watch=false"})
    await desk.ask(RUN, {"command": "npm test && rm -rf ~"})
    await desk.ask("risky.login", {})

    listed = (await desk.client.get(f"{desk.org}/approvals")).json()
    cards = {(a["tool"], a["args"].get("command")): a["alwaysAllow"] for a in listed}

    whole = {"commandPrefix": None, "stillAsksWhenTainted": True, "exact": False, "site": None, "sends": None}
    assert cards[("demo.send_email", None)] == whole
    # A narrow start is suggested (up to three words, never a flag); people can widen it.
    assert cards[(RUN, "npm test -- --watch=false")] == {
        "commandPrefix": "npm test",
        "stillAsksWhenTainted": True,
        "site": None,
        "sends": None,
        "exact": False,
    }
    assert cards[(RUN, "npm test && rm -rf ~")] is None
    assert cards[("risky.login", None)] is None


async def test_a_command_rule_is_saved_with_the_words_its_commands_start_with(desk: Desk) -> None:
    asked = await desk.ask(RUN, {"command": "npm  test --watch=false"})

    decided = await desk.decide(asked, {"decision": "approve", "remember": {"commandPrefix": "  npm   test "}})

    assert decided.status_code == 200, decided.text
    (saved,) = (await desk.client.get(desk.rules_url)).json()
    assert (saved["tool"], saved["commandPrefix"], saved["title"]) == (RUN, "npm test", "Run a command")


@pytest.mark.parametrize(
    ("tool", "args", "remember", "error"),
    [
        ("risky.login", {}, {}, "Actions that need a login can't be always allowed. Approve each one."),
        ("risky.wipe", {}, {}, "Actions that can't be undone can't be always allowed. Approve each one."),
        ("risky.buy", {}, {}, "Actions that spend money can't be always allowed. Approve each one."),
        (
            RUN,
            {"command": "npm test"},
            {},
            "Say which commands to always allow: the words they start with, like npm test.",
        ),
        (RUN, {"command": "npm test"}, {"commandPrefix": "npm run"}, "This command doesn't start with “npm run”."),
        (RUN, {"command": "npm test"}, {"commandPrefix": "npm test;"}, CHAINED),
        (RUN, {"command": "npm test | tee log"}, {"commandPrefix": "npm test"}, CHAINED),
        (
            "demo.send_email",
            EMAIL,
            {"commandPrefix": "npm"},
            "Only commands are always allowed by the words they start with.",
        ),
    ],
)
async def test_always_allow_is_refused_past_the_fixed_limits_and_the_approval_still_waits(
    desk: Desk, tool: str, args: dict[str, Any], remember: dict[str, Any], error: str
) -> None:
    asked = await desk.ask(tool, args)

    refused = await desk.decide(asked, {"decision": "approve", "remember": remember})

    assert refused.status_code == 400
    assert refused.json() == {"detail": error}
    assert (await desk.client.get(desk.rules_url)).json() == []
    assert asked.approval is not None
    still = (await desk.client.get(f"{desk.org}/approvals/{asked.approval.id}")).json()
    assert still["status"] == "pending"


async def test_always_allow_goes_with_approve(desk: Desk) -> None:
    asked = await desk.ask("demo.send_email", EMAIL)

    refused = await desk.decide(asked, {"decision": "deny", "remember": {}})

    assert refused.status_code == 400
    assert refused.json() == {"detail": "Always allow goes with Approve."}


async def test_a_rule_is_saved_once_and_must_start_the_command_that_runs(desk: Desk) -> None:
    first = await desk.ask(RUN, {"command": "npm test"})
    second = await desk.ask(RUN, {"command": "npm test"})
    await desk.decide(first, {"decision": "approve", "remember": {"commandPrefix": "npm test"}})

    # Edited to another command: the rule must start the command that runs.
    edited = {"command": "pnpm test"}
    wrong = await desk.decide(
        second, {"decision": "approve", "editedArgs": edited, "remember": {"commandPrefix": "npm test"}}
    )
    again = await desk.decide(second, {"decision": "approve", "remember": {"commandPrefix": "npm test"}})

    assert wrong.status_code == 400
    assert wrong.json() == {"detail": "This command doesn't start with “npm test”."}
    assert again.status_code == 200, again.text
    assert len((await desk.client.get(desk.rules_url)).json()) == 1


async def test_owners_admins_and_whoever_saved_a_rule_can_remove_it(desk: Desk) -> None:
    asked = await desk.ask("demo.send_email", EMAIL)
    await desk.decide(asked, {"decision": "approve", "remember": {}})
    (saved,) = (await desk.client.get(desk.rules_url)).json()
    token = await _invite(desk.client, desk.org.rsplit("/", 1)[1], "sara@acme.dev")
    desk.client.cookies.clear()
    await sign_up(desk.client, name="Sara", email="sara@acme.dev")
    assert (await desk.client.post("/api/v1/invitations/accept", json={"token": token})).status_code == 200

    # Sara, a member, sees the bot's rules but can't remove Ali's.
    assert [r["id"] for r in (await desk.client.get(desk.rules_url)).json()] == [saved["id"]]
    refused = await desk.client.delete(f"{desk.rules_url}/{saved['id']}")
    assert refused.status_code == 403
    assert refused.json() == {"detail": "Only owners, admins and whoever saved this rule can remove it."}

    await _sign_in(desk.client, "ali@acme.dev")
    removed = await desk.client.delete(f"{desk.rules_url}/{saved['id']}")
    assert removed.status_code == 204
    assert (await desk.client.get(desk.rules_url)).json() == []
    gone = await desk.client.delete(f"{desk.rules_url}/{saved['id']}")
    assert gone.status_code == 404
    assert gone.json() == {"detail": "This rule doesn't exist any more."}
    assert (await desk.next_call("demo.send_email", EMAIL)).decision == "ask"


async def test_another_organization_cannot_see_or_remove_a_bots_rules(desk: Desk) -> None:
    asked = await desk.ask("demo.send_email", EMAIL)
    await desk.decide(asked, {"decision": "approve", "remember": {}})
    (saved,) = (await desk.client.get(desk.rules_url)).json()
    desk.client.cookies.clear()
    await sign_up(desk.client, name="Mallory", email="mallory@evil.dev")

    assert (await desk.client.get(desk.rules_url)).status_code == 404
    assert (await desk.client.delete(f"{desk.rules_url}/{saved['id']}")).status_code == 404
