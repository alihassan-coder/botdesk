"""What the bot reads for each task command (slash_command_service), and that the menu's list is
complete and in order. The HTTP path is in test_slash_commands.py; these check the words."""

import pytest

from src.plugins.registry import build_registry
from src.plugins.web import WEB_HELPERS
from src.services import slash_command_service
from src.services.slash_command_service import SLASH_COMMAND_PART


def reads(name: str, args: str = "", *, memory_on: bool = True) -> str:
    text = slash_command_service.instruction_of(
        [{"type": SLASH_COMMAND_PART, "name": name, "args": args}], memory_on=memory_on
    )
    assert text is not None
    return text


def test_the_menu_lists_every_command_once_in_order() -> None:
    names = [command.name for command in slash_command_service.catalogue()]
    assert names == ["help", "summarize", "research", "remember", "forget", "routine", "approvals", "new", "stop"]
    kinds = {command.name: command.kind for command in slash_command_service.catalogue()}
    assert kinds == {
        "help": "app",
        "summarize": "task",
        "research": "task",
        "remember": "task",
        "forget": "app",
        "routine": "app",
        "approvals": "app",
        "new": "direct",
        "stop": "app",
    }


def test_every_task_command_has_words_for_the_bot_and_others_have_none() -> None:
    for command in slash_command_service.catalogue():
        assert (command.instruction is not None) == (command.kind == "task"), command.name
        assert command.title and command.description, command.name


def test_research_asks_for_several_sources_and_links() -> None:
    text = reads("research", "best CRM for a small team")
    assert "best CRM for a small team" in text
    assert "several independent sources" in text and "sources you used" in text
    assert "couldn't confirm" in text  # honest about gaps
    assert "no tool that can search" in text  # no web tools: says so instead of pretending


def test_research_always_sends_out_helpers_by_the_name_the_bot_knows_the_tool_by() -> None:
    helpers = build_registry([]).get(WEB_HELPERS)
    assert helpers is not None
    assert f"{helpers.model_name}, always use it" in reads("research", "best CRM for a small team")


def test_research_without_a_question_asks_for_one() -> None:
    assert "what to research" in reads("research")


def test_remember_keeps_what_the_person_said() -> None:
    text = reads("remember", "I like short replies")
    assert "I like short replies" in text and "remember" in text


def test_remember_never_claims_to_save_when_memory_is_off() -> None:
    text = reads("remember", "I like short replies", memory_on=False)
    assert "turned off" in text and "nothing will be saved" in text


def test_remember_without_words_asks_what_to_remember() -> None:
    assert "what to remember" in reads("remember")


@pytest.mark.parametrize("name", ["help", "stop", "forget", "routine", "approvals", "new"])
def test_commands_the_bot_doesnt_do_have_no_instruction(name: str) -> None:
    parts = [{"type": SLASH_COMMAND_PART, "name": name, "args": ""}]
    assert slash_command_service.instruction_of(parts) is None


def test_a_removed_command_is_read_as_its_text() -> None:
    parts = [{"type": SLASH_COMMAND_PART, "name": "gone", "args": "x"}]
    assert slash_command_service.instruction_of(parts) is None


@pytest.mark.parametrize("text", ["/forget my address", "/routine every day", "/approvals", "/help", "/stop"])
def test_app_commands_are_refused_when_sent(text: str) -> None:
    from src.core.errors import BadRequest

    with pytest.raises(BadRequest):
        slash_command_service.message_part(text)
