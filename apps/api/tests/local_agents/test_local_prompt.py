"""What a local agent is asked (ADR 0033): the chat's last 30 messages, oldest first, each as `[Name] text`
(bots as `[@handle]`), cut from the oldest end to fit 100,000 characters, then one closing paragraph. When
the turn continues an agent session, only the messages after the previous turn's trigger."""

from src.runtime.local_prompt import PROMPT_CHARS, TurnLine, local_turn_prompt

CLOSING = (
    "You are @coder, a bot in BotDesk, working in this folder on the member's computer. Answer the last "
    "message. Your final message is posted in the chat as your reply."
)


def _person(message_id: str, text: str, author: str = "Ali (@ali)") -> TurnLine:
    return TurnLine(message_id=message_id, author_type="user", author=author, text=text)


def _bot(message_id: str, text: str, author: str = "Coder (@coder)") -> TurnLine:
    return TurnLine(message_id=message_id, author_type="bot", author=author, text=text)


def test_the_chat_comes_oldest_first_with_who_wrote_each_message_then_the_closing() -> None:
    lines = [
        _person("m1", "The tests fail on main."),
        _bot("m2", "Which test?", author="Reader (@reader)"),
        _person("m3", "@coder fix the failing test", author="Sara (@sara)"),
        TurnLine(message_id="m4", author_type="user", author="", text="It's time for your routine."),
    ]

    prompt = local_turn_prompt(lines, handle="coder")

    assert prompt == (
        "[Ali] The tests fail on main.\n\n"
        "[@reader] Which test?\n\n"
        "[Sara] @coder fix the failing test\n\n"
        "[Someone] It's time for your routine.\n\n" + CLOSING
    )


def test_only_the_last_30_messages_and_at_most_100_000_characters_from_the_oldest_end() -> None:
    lines = [_person(f"m{n}", f"message {n}") for n in range(40)]
    prompt = local_turn_prompt(lines, handle="coder")
    assert prompt.startswith("[Ali] message 10\n\n") and "message 9\n" not in prompt

    big = [_person("old", "o" * 60_000), _person("mid", "m" * 30_000), _person("new", "n" * 20_000)]
    prompt = local_turn_prompt(big, handle="coder")
    assert len(prompt) <= PROMPT_CHARS
    assert prompt.startswith("[Ali] mmm") and "ooo" not in prompt and prompt.endswith(CLOSING)

    huge = [_person("only", "x" * 150_000 + "the end")]
    prompt = local_turn_prompt(huge, handle="coder")
    assert len(prompt) <= PROMPT_CHARS
    assert prompt.startswith("[Ali] xxx") and "the end\n\n" + CLOSING in prompt


def test_a_continued_session_reads_only_what_came_after_the_previous_turns_trigger() -> None:
    lines = [
        _person("m1", "Fix the login bug"),
        _bot("m2", "Fixed it in auth.ts."),
        _person("m3", "Thanks. Now add a test."),
    ]

    assert local_turn_prompt(lines, handle="coder", after_message_id="m1") == (
        "[@coder] Fixed it in auth.ts.\n\n[Ali] Thanks. Now add a test.\n\n" + CLOSING
    )
    # A trigger that isn't in the chat any more (after /new, or long ago): the whole window.
    assert local_turn_prompt(lines, handle="coder", after_message_id="gone").startswith("[Ali] Fix the login bug")
