"""How bots work (ADR 0020 §7): every bot gets the working method; a bot with a cloud computer
also gets the computer's habits."""

import pytest

from src.runtime.prompt import COMPUTER, WORKING_METHOD, build_prompt


def system(**options: object) -> str:
    return str(build_prompt(bot_name="Codi", instructions="", memories=[], history=[], **options)[0].content)  # type: ignore[arg-type]


def test_every_bot_gets_the_working_method_and_it_stays_short() -> None:
    assert WORKING_METHOD in system()
    assert len(WORKING_METHOD) < 1_600  # read at every step of every run


@pytest.mark.parametrize(
    ("habit", "words"),
    [
        ("says what it's about to do, and does it at once", ("about to do", "in the same answer")),
        ("goes on until the job is finished", ("finish the job", "keep going", "until all of it is done")),
        ("never pretends to be working on it", ("never say", "unless a tool has set that up")),
        ("hands over a file, not a wall of text", ("is a file",)),
        ("looks things up instead of guessing", ("guessing", "never invent")),
        ("shows the plan of a longer job", ("update_plan",)),
        ("asks for independent lookups in one step", ("together", "tool calls")),
        ("opens addresses as it was given them (ADR 0037)", ("web address", "exactly")),
        ("changes its approach when a tool fails", ("fails", "another way")),
        ("checks before it says it's done", ("before you say", "check")),
        ("shows evidence, and what isn't done", ("evidence", "isn't done")),
        ("asks one question at most", ("question", "at most one")),
    ],
)
def test_the_working_method_asks_for(habit: str, words: tuple[str, ...]) -> None:
    method = WORKING_METHOD.lower()
    assert all(word in method for word in words), habit


def test_only_a_bot_with_a_computer_is_told_how_to_work_on_it() -> None:
    assert COMPUTER not in system()
    with_computer = system(has_computer=True)
    assert COMPUTER in with_computer
    for habit in ("computer__inspect", "computer__run", "non-interactive", "exit code", "Never print secrets"):
        assert habit in with_computer
