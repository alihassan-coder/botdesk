"""What a run did, in words, from its recorded tool calls (pure: no database)."""

from src.plugins.registry import build_registry
from src.services.away_actions import Did, ToolCount, describe

REGISTRY = build_registry(["demo"])


def texts(*counts: ToolCount, files: list[str] | None = None) -> list[str]:
    return [line.text for line in describe(counts, files or [], REGISTRY)]


def test_calls_that_mean_the_same_to_a_person_are_counted_together() -> None:
    sent = ToolCount("gmail.send", "external-send", 2)
    from_a_draft = ToolCount("gmail.send_draft", "external-send", 1)
    assert texts(sent, from_a_draft) == ["Sent 3 emails"]
    assert texts(ToolCount("gmail.send", "external-send", 1)) == ["Sent an email"]


def test_a_saved_file_is_named_and_several_are_counted() -> None:
    saved = ToolCount("files.save", "write-internal", 2)
    assert texts(saved, files=["reports/march.pdf"]) == ["Saved march.pdf"]  # the same file, saved twice
    assert texts(saved, files=["a.md", "b.md"]) == ["Saved 2 files"]
    assert texts(saved) == ["Saved 2 files"]  # since deleted, or saved over by a later run
    assert texts(ToolCount("files.save", "write-internal", 1)) == ["Saved a file"]


def test_looking_things_up_comes_after_what_was_done_and_is_marked() -> None:
    lines = describe(
        [ToolCount("browser.open", "read", 4), ToolCount("gmail.create_draft", "write-external", 1)], [], REGISTRY
    )
    assert lines == [Did("Drafted an email", 1), Did("Read web pages", 4, looked=True)]


def test_a_page_opened_after_reading_outside_text_is_still_only_looking() -> None:
    """Its call is recorded as "external-send" then (ADR 0004 §5)."""
    lines = describe(
        [ToolCount("browser.open", "external-send", 1), ToolCount("demo.search_kb", "external-send", 1)], [], REGISTRY
    )
    assert [line.looked for line in lines] == [True, True]


def test_a_handoff_is_not_an_action_its_task_is_shown_instead() -> None:
    assert texts(ToolCount("team.handoff", "write-internal", 2)) == []


def test_the_demos_pretend_email_never_reads_as_a_real_one() -> None:
    assert texts(ToolCount("demo.send_email", "external-send", 1)) == ["Sent a pretend email"]


def test_any_other_tool_goes_by_the_name_people_see() -> None:
    assert texts(ToolCount("demo.call_api", "write-external", 3)) == ["Used “Call the demo API” in Demo, 3 times"]
    assert texts(ToolCount("mcp-x.create_issue", "write-external", 1)) == ["Used “Create issue”"]  # its server is gone
    assert texts(ToolCount("mcp-x.{0}", "write-external", 1)) == ["Used “0”"]  # a name can't break the sentence


def test_a_local_agents_steps_go_by_what_they_can_change() -> None:
    assert texts(
        ToolCount("local.claude-code.Read", "read", 9),
        ToolCount("local.claude-code.Edit", "write-external", 2),
        ToolCount("local.claude-code.Bash", "destructive", 5),
    ) == ["Made 2 file changes on your computer", "Took 5 steps on your computer", "Read files on your computer"]
