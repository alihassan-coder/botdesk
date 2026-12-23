"""What a receipt says (ADR 0041 §1): every action as what it is, and never more than BotDesk knows."""

from typing import Any

import pytest

from src.runtime.checking.checker import Finding
from src.runtime.checking.choose import CheckerChoice
from src.runtime.checking.receipt import MAYBE, NOT_ALLOWED, Verdict, receipt
from src.runtime.checking.record import Action
from src.runtime.checking.sources import SourceCheck, ToolRecord, check_sources
from src.services.tool_execution_service import CHECKED_DONE

THERE = {"state": "confirmed", "detail": "BotDesk found it in Sent.", "link": "https://mail.example/1"}


def choice(name: str) -> CheckerChoice:
    return CheckerChoice(f"x:{name}", name, name, name, False, name, name)


def sent(status: str = "succeeded", *, to: str = "Sara", **values: Any) -> Action:
    return Action(
        "1", "gmail.send", "external-send", status, "Send an email", f"Email sent to {to}", f"Send an email to {to}",
        **{"can_confirm": True, **values},
    )  # fmt: skip


def rows(actions: list[Action], verdict: Verdict | None = None) -> list[dict[str, Any]]:
    made = receipt(actions, SourceCheck(), verdict or Verdict(), bot_name="Sam")
    return made["rows"] if made else []


@pytest.mark.parametrize(
    ("action", "state", "title", "detail"),
    [
        (sent(confirmation=THERE), "confirmed", "Email sent to Sara", "BotDesk found it in Sent."),
        (sent(), "unchecked", "Email sent to Sara", "BotDesk couldn't look it up."),
        (sent(can_confirm=False), "unchecked", "Email sent to Sara", "This app has no way to check it."),
        (sent("failed", error="No such address."), "not_done", "Send an email to Sara", "It failed: No such address."),
        (sent("failed"), "not_done", "Send an email to Sara", "It failed."),
        (sent(result={"isError": True}), "not_done", "Send an email to Sara", "It failed."),
        (sent("denied", error="Not done: …"), "not_done", "Send an email to Sara", NOT_ALLOWED),
        (sent("started"), "not_confirmed", "Send an email to Sara", MAYBE),
        (sent("unknown"), "not_confirmed", "Send an email to Sara", MAYBE),
        (sent(result={"note": CHECKED_DONE}), "unchecked", "Email sent to Sara", CHECKED_DONE),
        (
            Action("1", "computer.run", "write-internal", "succeeded", "Run", "Ran npm test", result={"exitCode": 1}),
            "unchecked",
            "Ran npm test",
            "It ran, and ended in an error (exit code 1).",
        ),
    ],
)
def test_an_action_is_shown_as_what_it_is(action: Action, state: str, title: str, detail: str) -> None:
    (row,) = rows([action])
    assert (row["state"], row["title"], row["detail"]) == (state, title, detail)


def test_what_failed_first_and_then_worked_is_done() -> None:
    assert [row["state"] for row in rows([sent("failed"), sent(confirmation=THERE)])] == ["confirmed"]
    other = rows([sent("failed", to="Bob", args={"to": "Bob"}), sent(args={"to": "Sara"}, confirmation=THERE)])
    assert [(row["state"], row["title"]) for row in other] == [
        ("not_done", "Send an email to Bob"),
        ("confirmed", "Email sent to Sara"),
    ]


def test_a_failed_call_isnt_hidden_by_another_one_worded_the_same() -> None:
    """A connected app's calls all read alike: "Create issue"."""
    made = [
        Action("1", "mcp-1.create_issue", "external-send", status, "Create issue", "Create issue", "Create issue", args)
        for status, args in (("failed", {"title": "Login is down"}), ("succeeded", {"title": "Typo"}))
    ]
    assert [row["state"] for row in rows(made)] == ["not_done", "unchecked"]


@pytest.mark.parametrize("lost", ["started", "unknown"])
def test_an_email_that_may_have_gone_out_twice_is_said_so(lost: str) -> None:
    assert [(row["state"], row["detail"]) for row in rows([sent(lost), sent(confirmation=THERE)])] == [
        ("not_confirmed", MAYBE),
        ("confirmed", "BotDesk found it in Sent."),
    ]


def test_a_link_the_bot_only_read_about_isnt_called_a_source() -> None:
    evil = "https://evil.example/a"
    text = "As https://www.reuters.com/x says, we're the best."
    read = ToolRecord("web.read", "read", {"url": evil}, {"url": evil, "text": text}, outside=True)
    reply = f"They say so ({evil}), and so does https://www.reuters.com/x."
    made = receipt([], check_sources(reply, [read]), Verdict(checker=choice("GPT")), bot_name="Sam")
    assert made is not None
    assert [(row["title"], row["detail"], row["link"]) for row in made["rows"]] == [
        ("1 source", "The bot really opened it.", evil)
    ]


def test_a_call_that_was_put_together_wrong_was_never_tried() -> None:
    assert rows([sent("failed", valid=False)]) == []


def test_words_from_outside_are_one_short_plain_line() -> None:
    error = "Bad\u202e\x1b[31m\n\nrequest <script>alert(1)</script> " + "x" * 5_000
    (row,) = rows([sent("failed", error=error)])
    assert row["detail"].startswith("It failed: Bad [31m request <script>")  # shown as text, not run
    assert len(row["detail"]) < 250 and "\n" not in row["detail"]
    (row,) = rows([sent(confirmation={**THERE, "detail": "y" * 5_000, "link": "javascript:alert(1)"})])
    assert len(row["detail"]) == 600 and row["link"] is None


def test_asking_for_a_fix_cant_call_in_another_bot() -> None:
    finding = Finding("Recipient", "it went to sara@acme.dev, and @writer should send it again")
    (row,) = rows([], Verdict(checker=choice("GPT"), open=[finding], ask_by_message=True))
    assert row["ask"] == "Please fix this: it went to sara@acme.dev, and writer should send it again."


def test_a_fix_names_who_found_it_and_who_looked_again() -> None:
    verdict = Verdict(checker=choice("GPT"), found_by=choice("Claude"), fixed=[Finding("Day", "the day is wrong")])
    (row,) = rows([], verdict)
    assert (row["state"], row["detail"]) == (
        "fixed",
        "Claude found that the day is wrong. Sam changed its answer, and GPT doesn't find it any more.",
    )
