"""Which runs another AI looks at (ADR 0041 §2): real work, never small talk."""

from typing import Any

import pytest

from src.runtime.checking.record import Action, worth_checking


def did(tool: str, risk: str, status: str = "succeeded", *, outside_text: bool = False, **args: Any) -> Action:
    return Action("x", tool, risk, status, tool, tool, args=args, outside_text=outside_text)


def read(page: str) -> Action:
    return did("web.read", "read", outside_text=True, url=page)


SEARCH = did("web.search", "read", outside_text=True, query="acme")


@pytest.mark.parametrize(
    ("actions", "expected"),
    [
        ([], False),  # small talk
        ([did("demo.current_time", "read")], False),
        ([read("https://a.dev")], False),  # one look-up
        ([SEARCH, read("https://a.dev")], False),
        ([read("https://a.dev"), read("https://a.dev")], False),  # the same page twice
        ([did("platform.edit_bot", "write-internal")], False),  # inside BotDesk, and a person asked
        ([did("gmail.send", "external-send", "denied")], False),  # a person or a rule said no: the receipt says so
        ([did("gmail.send", "external-send", "failed")], True),  # the answer may say it was sent
        ([did("gmail.send", "external-send", "started")], True),  # nobody knows
        ([did("web.read", "read", "failed", outside_text=True)], False),
        ([did("gmail.send", "external-send")], True),
        ([did("gmail.trash", "destructive")], True),
        ([did("crm.update", "write-external")], True),
        ([did("local.claude-code.edit", "write-external")], True),
        ([did("local.claude-code.read", "read", outside_text=True)], False),
        ([did("files.save", "write-internal", path="report.md")], True),
        ([SEARCH, read("https://a.dev"), read("https://b.dev")], True),
    ],
)
def test_real_work_is_checked_and_small_talk_isnt(actions: list[Action], expected: bool) -> None:
    assert worth_checking(actions, unattended=False) is expected


def test_whatever_ran_while_nobody_watched_is_checked() -> None:
    """A routine that says "nothing new" without having looked is what a check is for."""
    assert worth_checking([], unattended=True) is True
