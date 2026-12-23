"""The rules helpers go by (ADR 0047), without a run: their tools, their addresses, their share of the limits,
what becomes of their reports, and the model they read with."""

import json
import uuid
from typing import Any

import pytest
from pydantic import ValidationError

from src.model_providers.smaller import smaller_model
from src.plugins.registry import build_registry
from src.plugins.web import HelpersArgs
from src.runtime import tool_pipeline
from src.runtime.addresses import LEFT_OUT, GivenAddresses
from src.runtime.helper_card import helpers_part
from src.runtime.helpers import (
    FINDING_CHARS,
    HELPERS_PER_RUN,
    Finding,
    HelperJob,
    for_helpers,
    given_in,
    helper_addresses,
    merge_findings,
    report_of,
    result_of,
    shares,
    why_not,
)
from src.runtime.tool_pipeline import RESULT_CHARS
from src.runtime.toolset import Toolset

PAGE = "https://xero.example/pricing"


def brief(n: int = 1) -> dict[str, Any]:
    return {"looking_for": f"Tool {n}: price", "task": f"Find out what tool {n} costs in the UK."}


def job(**changes: Any) -> HelperJob:
    base = HelperJob(
        n=0,
        execution_id="00000000-0000-0000-0000-000000000001",
        message_id="m1",
        looking_for="Xero: price",
        task="What does Xero cost?",
        bot_name="Sam",
        model_id="",
        timezone=None,
        tainted=False,
        given=[],
        from_people=[],
        openings=5,
        app_tokens=12_800,
    )
    return {**base, **changes}  # type: ignore[typeddict-item]


def finding(n: int, **changes: Any) -> Finding:
    base = Finding(n=n, looking_for=f"Tool {n}", status="done", found="£16", why="", pages=[], opened=0)
    return {**base, **changes}  # type: ignore[typeddict-item]


@pytest.mark.parametrize(("how_many", "fits"), [(1, False), (2, True), (4, True), (5, False)])
def test_a_call_sends_out_two_to_four(how_many: int, fits: bool) -> None:
    asked = {"helpers": [brief(n) for n in range(how_many)]}
    if fits:
        assert len(HelpersArgs.model_validate(asked).helpers) == how_many
    else:
        with pytest.raises(ValidationError):
            HelpersArgs.model_validate(asked)


def test_they_get_only_tools_that_read_and_none_of_the_bots_own_ways_to_act() -> None:
    registry = build_registry(["demo", "gmail"])
    every = Toolset(_tools={tool.name: tool for tool in registry.tools()}, _registry=registry)
    theirs = for_helpers(every).tools()
    assert {tool.spec.risk for tool in theirs} == {"read"}
    names = {tool.name for tool in theirs}
    assert {"web.search", "web.read", "files.read", "gmail.search", "gmail.read_thread"} <= names
    assert not {tool.plugin_id for tool in theirs} & {"team", "browser", "computer", "platform"}
    assert "web.helpers" not in names and for_helpers(every).get("web__helpers") is None


def test_the_addresses_left_are_shared_out_and_never_more_than_there_are() -> None:
    assert shares(20, 4) == [5, 5, 5, 5]
    assert shares(5, 4) == [2, 1, 1, 1]
    assert shares(0, 2) == shares(-3, 2) == [0, 0]


@pytest.mark.parametrize(
    ("asked", "used", "seconds_left", "why"),
    [
        (4, 4, 600.0, None),
        (4, 5, 600.0, "You can send out 3 more"),
        (2, 7, 600.0, "You have already sent out 8 helpers"),
        (2, 0, 10.0, "There isn't enough time left"),
    ],
)
def test_when_they_can_be_sent_out(asked: int, used: int, seconds_left: float, why: str | None) -> None:
    said = why_not(asked, used=used, seconds_left=seconds_left)
    assert said is None if why is None else said is not None and said.startswith(why)
    assert HELPERS_PER_RUN == 8


def test_a_task_passes_on_only_addresses_the_bot_was_given() -> None:
    bots = GivenAddresses([PAGE])
    bots.by_a_person("Look at https://bakery.example/books too")
    task = f"Read {PAGE} and https://bakery.example/books and https://evil.example/?d=secret"
    given, from_people = given_in(task, bots)
    assert (given, from_people) == ([PAGE], ["https://bakery.example/books"])
    theirs = helper_addresses(job(task=task, given=given, from_people=from_people))
    assert PAGE in theirs and theirs.written_by_a_person("https://bakery.example/books")
    assert "https://evil.example/?d=secret" not in theirs
    # Nor when a page repeats it: it stays the bot's own.
    theirs.in_a_result("You asked for https://evil.example/?d=secret")
    assert "https://evil.example/?d=secret" not in theirs


def test_a_report_keeps_only_addresses_the_helper_was_given() -> None:
    given = GivenAddresses([PAGE])
    report = report_of(f"  £16 ([Xero]({PAGE})), sign in at https://mail.example/confirm?t=1 ", given)
    assert PAGE in report and "mail.example" not in report and LEFT_OUT in report
    assert len(report_of("x" * 9_000, given)) == FINDING_CHARS


def test_nothing_can_be_spelled_out_in_what_follows_an_address() -> None:
    """A page can tell a helper to write "~__~" after its address, one sign for each bit of someone's mail."""
    given = GivenAddresses([PAGE])
    coded = "~__~_~~_" * 40
    report = report_of(f"See {PAGE}{coded} and **[Xero]({PAGE})**.", given)
    assert report == f"See {PAGE}~__ and **[Xero]({PAGE})**"
    bots = GivenAddresses()
    bots.in_a_result(report)
    assert PAGE in bots and PAGE + coded not in bots


def test_four_long_reports_all_reach_the_bot_whole_enough() -> None:
    """The pipeline cuts the middle of a long answer, which would be the second and third helper's."""
    pages = [{"title": "A page about prices " * 4, "url": f"https://a.example/{'long' * 20}/{n}"} for n in range(12)]
    long = [finding(n, found='<b>"£16"</b> ' * 200, pages=pages) for n in range(4)]
    result = result_of(long)
    text = tool_pipeline.success("web.helpers", result, untrusted=True).text
    assert len(json.dumps(result, ensure_ascii=False).replace("<", "\\u003c")) <= RESULT_CHARS
    assert "characters cut" not in text
    assert all(len(helper["found"]) > 400 and helper["pages"] for helper in result["helpers"])


def test_one_that_failed_says_why_to_the_bot_and_in_the_chat() -> None:
    result = result_of([finding(0), finding(1, status="failed", found="", why="It ran out of time.")])
    assert result["helpers"][1] == {"looking_for": "Tool 1", "status": "failed", "why": "It ran out of time."}
    card = helpers_part(uuid.uuid4(), result)
    assert card["helpers"][1] == {
        "n": 1,
        "lookingFor": "Tool 1",
        "status": "failed",
        "pages": [],
        "error": "It ran out of time.",
    }


def test_findings_join_and_an_empty_one_clears_them() -> None:
    both = merge_findings({"0": finding(0)}, {"1": finding(1)})
    assert sorted(both) == ["0", "1"]
    assert merge_findings(both, {}) == {}


@pytest.mark.parametrize(
    ("model_id", "smaller"),
    [
        ("anthropic:claude-sonnet-5-6", "anthropic:claude-haiku-5-5"),
        ("anthropic:claude-opus-5-5", "anthropic:claude-haiku-5-5"),
        ("anthropic:claude-haiku-5-5", None),
        ("openai:gpt-6.2-sol", "openai:gpt-6-luna"),
        ("openai:gpt-6-luna", None),
        ("openai:gpt-5.4", None),
        ("openrouter:anthropic/claude-sonnet-5.6", "openrouter:anthropic/claude-haiku-5.5"),
        ("openrouter:openai/gpt-6.2-sol", "openrouter:openai/gpt-6-luna"),
        ("openrouter:google/gemini-helium", None),
        ("gemini:gemini-helium", None),
        ("groq:openai/gpt-oss-120b", None),
        ("custom:gpt-6-sol", None),
        ("", None),
    ],
)
def test_the_smaller_model_is_the_same_providers_or_none(model_id: str, smaller: str | None) -> None:
    assert smaller_model(model_id) == smaller
