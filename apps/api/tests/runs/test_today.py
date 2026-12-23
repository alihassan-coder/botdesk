"""Bots know today's date and the time where the person asking is: `now_text`, and where it stands in the
prompt (in a note right before the message it answers, so providers can still cache what comes before it)."""

from datetime import UTC, datetime

import pytest
from langchain_core.messages import HumanMessage

from src.runtime.chat_model import StandInModel
from src.runtime.prompt import MEMORIES_INTRO, HistoryLine, build_prompt, later_text, now_text

NOW = datetime(2026, 12, 22, 10, 40, 31, tzinfo=UTC)


@pytest.mark.parametrize(
    ("timezone", "text"),
    [
        ("Asia/Karachi", "Today is Tuesday 22 December 2026, 15:40 in Asia/Karachi."),
        ("Pacific/Auckland", "Today is Tuesday 22 December 2026, 23:40 in Pacific/Auckland."),
        ("Pacific/Kiritimati", "Today is Wednesday 23 December 2026, 00:40 in Pacific/Kiritimati."),
        (None, "Today is Tuesday 22 December 2026, 10:40 in UTC."),
        ("", "Today is Tuesday 22 December 2026, 10:40 in UTC."),
        ("Mars/Olympus", "Today is Tuesday 22 December 2026, 10:40 in UTC."),  # a zone nobody knows
        ("../../etc/passwd", "Today is Tuesday 22 December 2026, 10:40 in UTC."),
    ],
)
def test_the_date_and_time_are_the_persons_own(timezone: str | None, text: str) -> None:
    assert now_text(NOW, timezone) == text


def test_the_day_has_no_leading_zero() -> None:
    assert "Friday 1 January 2027" in now_text(datetime(2027, 1, 1, tzinfo=UTC), "UTC")


def test_the_time_and_memories_come_right_before_the_message_so_the_rest_stays_cached() -> None:
    prompt = build_prompt(
        bot_name="Scout",
        instructions="Be kind.",
        memories=["Likes tea"],
        history=[HistoryLine(False, "Hi"), HistoryLine(True, "Hello!"), HistoryLine(False, "What day is it?")],
        summary="We met.",
        today=now_text(NOW, None),
    )
    system, summary, *chat, note, message = [str(m.content) for m in prompt]
    assert "Be kind." in system and "Likes tea" not in system and "Today is" not in system
    assert "We met." in summary
    assert chat == ["Hi", "Hello!"]
    assert note == f"[BotDesk] {now_text(NOW, None)}\n\n{MEMORIES_INTRO}\n- Likes tea"
    assert message == "What day is it?"


def test_the_stand_in_still_reports_a_tool_after_a_long_wait() -> None:
    """The note that tells a later time isn't what it answers."""
    asked = HumanMessage("/tool demo.create_note title=Plan")
    note = HumanMessage(later_text(NOW, "Asia/Karachi"))
    assert note.text == "[BotDesk] It's now Tuesday 22 December 2026, 15:40 in Asia/Karachi."
    assert StandInModel()._respond([asked, note])[1] is not None
