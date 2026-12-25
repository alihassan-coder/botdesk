"""When a follow-up is due, from what the bot asked for, on its person's clock."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from src.services.follow_up_when import BadTime, When, end_of

BERLIN = ZoneInfo("Europe/Berlin")
NOW = datetime(2027, 3, 1, 9, 0, tzinfo=UTC)  # 10:00 in Berlin


def test_a_date_and_time_is_on_the_persons_own_clock() -> None:
    assert When(at="2027-03-04 09:00").due(NOW, BERLIN) == datetime(2027, 3, 4, 8, 0, tzinfo=UTC)
    assert When(at="2027-03-04T09:00").due(NOW, ZoneInfo("Asia/Karachi")) == datetime(2027, 3, 4, 4, 0, tzinfo=UTC)


def test_a_time_that_says_its_own_offset_is_taken_at_its_word() -> None:
    assert When(at="2027-03-04T09:00:00+05:00").due(NOW, BERLIN) == datetime(2027, 3, 4, 4, 0, tzinfo=UTC)


def test_in_some_days_is_the_same_time_of_day_after_the_clocks_change() -> None:
    before = datetime(2027, 3, 26, 8, 0, tzinfo=UTC)  # Friday 09:00 in Berlin; the clocks go forward on Sunday 28 March
    due = When(in_days=3).due(before, BERLIN)
    assert due.astimezone(BERLIN).strftime("%a %H:%M") == "Mon 09:00"
    assert due - before == timedelta(days=3) - timedelta(hours=1)


def test_minutes_and_hours_pass_as_they_do() -> None:
    before = datetime(2027, 3, 27, 23, 30, tzinfo=UTC)  # half an hour before the hour that is skipped in Berlin
    assert When(in_hours=2).due(before, BERLIN) == before + timedelta(hours=2)
    assert When(in_minutes=30).due(NOW, BERLIN) == NOW + timedelta(minutes=30)


def test_a_time_the_clock_jumps_over_is_an_hour_later_and_one_that_comes_twice_is_the_first() -> None:
    skipped = When(at="2027-03-28 02:30").due(NOW, BERLIN)
    assert skipped.astimezone(BERLIN).strftime("%H:%M") == "03:30"
    twice = When(at="2027-10-31 02:30").due(datetime(2027, 10, 30, tzinfo=UTC), BERLIN)
    assert twice == datetime(2027, 10, 31, 0, 30, tzinfo=UTC)  # still summer time


@pytest.mark.parametrize(
    ("asked", "says"),
    [
        (When(), "in one way"),
        (When(in_days=1, in_hours=2), "in one way"),
        (When(in_minutes=4), "at least 5 minutes ahead"),
        (When(at="2027-02-28 09:00"), "at least 5 minutes ahead"),
        (When(in_hours=91 * 24), "at most 90 days"),
        (When(at="2027-07-01 09:00"), "at most 90 days"),
        (When(at="Thursday"), "Write `at` as a date and a time"),
        (When(at="2027-03-04"), "Write `at` as a date and a time"),
        (When(at="2027-02-30 09:00"), "Write `at` as a date and a time"),
    ],
)
def test_what_it_refuses_says_what_to_write_instead(asked: When, says: str) -> None:
    with pytest.raises(BadTime, match=says):
        asked.due(NOW, BERLIN)


def test_an_end_given_as_a_date_lasts_to_the_end_of_that_day() -> None:
    assert end_of("2027-03-05", NOW, BERLIN) == datetime(2027, 3, 5, 22, 59, tzinfo=UTC)
    assert end_of("2027-03-05 17:00", NOW, BERLIN) == datetime(2027, 3, 5, 16, 0, tzinfo=UTC)
    for wrong in ("2027-02-28", "2027-07-01", "Friday"):
        with pytest.raises(BadTime):
            end_of(wrong, NOW, BERLIN)
