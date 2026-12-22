"""Bots know today's date and the time where the person asking is: `now_text`, and where it stands in the
prompt (last, and the same for a few minutes, so providers can still cache what comes before it)."""

from datetime import UTC, datetime, timedelta

import pytest

from src.runtime.prompt import CLOCK_STEP, build_prompt, now_text, prompt_clock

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


def test_the_prompts_clock_moves_in_steps_so_a_runs_steps_share_one_prompt() -> None:
    assert prompt_clock(NOW) == datetime(2026, 12, 22, 10, 40, tzinfo=UTC)
    assert prompt_clock(NOW + timedelta(minutes=4)) == prompt_clock(NOW)
    assert prompt_clock(NOW + CLOCK_STEP) == prompt_clock(NOW) + CLOCK_STEP


def test_the_date_comes_last_in_the_instructions_so_the_rest_stays_cached() -> None:
    def system(today: str) -> str:
        messages = build_prompt(
            bot_name="Scout",
            instructions="Be kind.",
            memories=["Likes tea"],
            history=[],
            summary="We met.",
            today=today,
        )
        return str(messages[0].content)

    monday, tuesday = now_text(NOW - timedelta(days=1), None), now_text(NOW, None)
    assert system(tuesday).endswith(tuesday)
    assert system(monday).removesuffix(monday) == system(tuesday).removesuffix(tuesday)
