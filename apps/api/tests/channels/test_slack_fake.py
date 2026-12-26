"""The pretend Slack refuses what the documentation says the real one refuses. A test that passes against a Slack
that takes everything proves nothing."""

import json
import time
from typing import Any

import httpx
import pytest

from tests.support.slack_fake import BOT_KEY, CALLS_A_MINUTE, FakeSlack, refusal

Json = dict[str, Any]


def words(text: str, kind: str = "plain_text") -> Json:
    return {"type": kind, "text": text}


def section(text: str) -> Json:
    return {"type": "section", "text": words(text)}


def button(**extra: Any) -> Json:
    return {"type": "button", "text": words("Go"), "action_id": "go.0", **extra}


def table(rows: int, columns: int, cell: str = "x") -> str:
    line = "|" + f" {cell} |" * columns
    return "\n".join([line, "|" + "---|" * columns, *([line] * (rows - 1))])


@pytest.mark.parametrize(
    ("said", "why"),
    [
        ({"blocks": [section("x")] * 50}, None),
        ({"blocks": [section("x")] * 51}, "invalid_blocks"),
        ({"blocks": [section("x" * 3_000)]}, None),
        ({"blocks": [section("x" * 3_001)]}, "invalid_blocks"),
        ({"blocks": [section("")]}, "invalid_blocks"),
        ({"blocks": [{"type": "header", "text": words("x" * 151)}]}, "invalid_blocks"),
        ({"blocks": [{"type": "context", "elements": [words("x")] * 11}]}, "invalid_blocks"),
        ({"blocks": [{"type": "actions", "elements": [button(action_id=f"go.{n}") for n in range(25)]}]}, None),
        (
            {"blocks": [{"type": "actions", "elements": [button(action_id=f"go.{n}") for n in range(26)]}]},
            "invalid_blocks",
        ),
        ({"blocks": [{"type": "actions", "elements": [button(), button()]}]}, "invalid_blocks"),
        ({"blocks": [{"type": "actions", "elements": [button(text=words("x" * 76))]}]}, "invalid_blocks"),
        ({"blocks": [{"type": "actions", "elements": [button(value="x" * 2_001)]}]}, "invalid_blocks"),
        ({"blocks": [{"type": "actions", "elements": [button(url="x" * 3_001)]}]}, "invalid_blocks"),
        ({"blocks": [{"type": "markdown", "text": "x" * 12_000}]}, None),
        ({"blocks": [{"type": "markdown", "text": "x" * 6_001}] * 2}, "msg_blocks_too_long"),
        ({"blocks": [{"type": "markdown", "text": table(100, 20)}]}, None),
        ({"blocks": [{"type": "markdown", "text": table(101, 2)}]}, "invalid_blocks"),
        ({"blocks": [{"type": "markdown", "text": table(2, 21)}]}, "invalid_blocks"),
        ({"blocks": [{"type": "markdown", "text": table(51, 2, "x" * 100)}]}, "invalid_blocks"),
        ({"text": "x" * 4_000}, None),
        ({"text": "x" * 4_001}, "msg_too_long"),
        ({"text": ""}, "no_text"),
    ],
)
def test_what_it_refuses(said: Json, why: str | None) -> None:
    assert refusal(said) == why


def test_no_two_messages_have_one_id(monkeypatch: pytest.MonkeyPatch) -> None:
    """The listener knows a message by it. Sixty written in one go had two in the same microsecond now and then."""
    monkeypatch.setattr(time, "time", lambda: 1_800_000_000.0)
    slack = FakeSlack()
    said = [slack.says("U0SARA", "Hi", ago=ago, deliver=False)["ts"] for ago in (0, 1200, 1200, 0, 1200)]
    assert len(set(said)) == 5


async def test_it_counts_the_calls_a_minute() -> None:
    slack = FakeSlack()
    now = 0.0
    slack.clock = lambda: now
    async with httpx.AsyncClient(transport=slack.transport) as http:

        async def ask(method: str) -> httpx.Response:
            form = {"channel": "D0SARA", "limit": json.dumps(1), "ts": "1.0"}
            headers = {"Authorization": f"Bearer {BOT_KEY}"}
            return await http.post(f"https://slack.com/api/{method}", data=form, headers=headers)

        for _ in range(CALLS_A_MINUTE["conversations.history"]):
            assert (await ask("conversations.history")).status_code == 200
        now = 20.0
        refused = await ask("conversations.history")
        assert (refused.status_code, refused.headers["retry-after"]) == (429, "41")
        assert (await ask("conversations.replies")).status_code == 200  # each method for itself
        now = 61.0
        assert (await ask("conversations.history")).status_code == 200
