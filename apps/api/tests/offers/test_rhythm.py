"""When somebody keeps asking at the same time (ADR 0065): working days, every day or every week, in their own time
zone, also over a weekend and a change of the clocks."""

from collections.abc import Sequence
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from src.runtime.rhythm import Asked, rhythm

KARACHI = ZoneInfo("Asia/Karachi")
BERLIN = ZoneInfo("Europe/Berlin")
NEW_YORK = ZoneInfo("America/New_York")
# 21 December 2026 is a Monday.
MON, TUE, WED, THU, FRI, SAT, SUN = (f"2026-12-{day}" for day in range(21, 28))


def times(*moments: str, zone: ZoneInfo = KARACHI, went_well: bool = True) -> list[Asked]:
    return [Asked(datetime.fromisoformat(each).replace(tzinfo=zone), went_well=went_well) for each in moments]


def found(asked: Sequence[Asked], zone: ZoneInfo = KARACHI) -> str | None:
    seen = rhythm(asked, zone)
    return seen.cron if seen else None


RHYTHMS = {
    "three working days": ([f"{WED} 09:05", f"{THU} 08:58", f"{FRI} 09:20"], "30 8 * * 1-5"),
    "three of four": ([f"{MON} 09:05", f"{TUE} 09:10", f"{THU} 09:20"], "0 9 * * 1-5"),
    "over a weekend": (["2026-12-17 09:05", "2026-12-18 09:10", f"{MON} 09:20"], "0 9 * * 1-5"),
    "on a weekend too": ([f"{FRI} 09:05", f"{SAT} 09:10", f"{SUN} 09:20"], "0 9 * * *"),
    "a weekend and Monday": (["2026-12-19 09:05", "2026-12-20 09:10", f"{MON} 09:20"], "0 9 * * *"),
    "three weeks running": (["2026-12-11 16:40", "2026-12-18 17:10", f"{FRI} 16:50"], "30 16 * * 5"),
    "on Sundays": (["2026-12-13 10:00", "2026-12-20 10:00", f"{SUN} 10:00"], "0 10 * * 0"),
    "once at another time too": ([f"{MON} 09:00", f"{TUE} 09:00", f"{WED} 17:00", f"{THU} 09:10"], "0 9 * * 1-5"),
    "twice on one of them": ([f"{MON} 09:00", f"{MON} 17:00", f"{TUE} 17:10", f"{WED} 17:20"], "0 17 * * 1-5"),
    "three hours apart": ([f"{MON} 08:00", f"{TUE} 11:00", f"{WED} 09:00"], "0 8 * * 1-5"),
    "at midnight": ([f"{MON} 00:00", f"{TUE} 00:10", f"{WED} 00:29"], "0 0 * * 1-5"),
}

NO_RHYTHM = {
    "once": [f"{MON} 09:00"],
    "twice": [f"{MON} 09:00", f"{TUE} 09:00"],
    "three times in one afternoon": [f"{MON} 14:00", f"{MON} 15:00", f"{MON} 16:00"],
    "too far apart in the day": [f"{MON} 08:00", f"{TUE} 11:01", f"{WED} 09:00"],
    "two days of the last four": [f"{MON} 09:00", f"{TUE} 09:00", f"{FRI} 09:00"],
    "two weeks": ["2026-12-18 09:00", f"{FRI} 09:00"],
    "a week missed": ["2026-12-04 09:00", "2026-12-18 09:00", f"{FRI} 09:00"],
    "monthly": ["2026-10-25 09:00", "2026-11-25 09:00", f"{FRI} 09:00"],
    "never": [],
}


@pytest.mark.parametrize(("moments", "cron"), RHYTHMS.values(), ids=RHYTHMS.keys())
def test_a_rhythm(moments: list[str], cron: str) -> None:
    assert found(times(*moments)) == cron


@pytest.mark.parametrize("moments", NO_RHYTHM.values(), ids=NO_RHYTHM.keys())
def test_no_rhythm(moments: list[str]) -> None:
    assert found(times(*moments)) is None


def test_it_names_the_times_that_show_it_the_oldest_first() -> None:
    asked = times("2026-12-14 09:00", f"{MON} 09:00", f"{WED} 17:00", f"{TUE} 09:00", f"{THU} 09:10")
    asked.sort(key=lambda each: each.at)
    seen = rhythm(asked, KARACHI)
    assert seen is not None
    assert [f"{each.at:%m-%d %H:%M}" for each in seen.times] == ["12-21 09:00", "12-22 09:00", "12-24 09:10"]


def test_the_days_are_the_persons_own() -> None:
    """Sunday evening in New York is Monday morning in Karachi: three working days here, a weekend in them there."""
    asked = times("2026-12-20 20:00", f"{MON} 20:00", f"{TUE} 20:00", zone=NEW_YORK)
    assert found(asked, NEW_YORK) == "0 20 * * *"
    assert found(asked, KARACHI) == "0 6 * * 1-5"


def test_nine_in_the_morning_stays_nine_when_the_clocks_change() -> None:
    """In Berlin they went back on Sunday, 25 October 2026: in UTC the times are an hour apart."""
    asked = times("2026-10-22 09:00", "2026-10-23 09:05", "2026-10-26 09:10", zone=BERLIN)
    assert found(asked, BERLIN) == "0 9 * * 1-5"
    assert found(times("2026-10-12 09:00", "2026-10-19 09:00", "2026-10-26 09:00", zone=BERLIN), BERLIN) == "0 9 * * 1"


def test_a_time_that_went_wrong_is_no_habit_to_build_on() -> None:
    asked = [*times(f"{MON} 09:00"), *times(f"{TUE} 09:00", went_well=False), *times(f"{WED} 09:00", f"{THU} 09:00")]
    assert found(asked) is None
    assert found([*asked, *times(f"{FRI} 09:00")]) is None  # Tuesday is still among the last four
    assert found([*asked, *times(f"{FRI} 09:00", "2026-12-28 09:00")]) == "0 9 * * 1-5"


def test_asked_again_at_once_because_it_went_wrong_is_one_time() -> None:
    asked = [
        *times(f"{MON} 09:00"),
        *times(f"{TUE} 09:00", went_well=False),
        *times(f"{TUE} 09:10", f"{WED} 09:20"),
    ]
    seen = rhythm(asked, KARACHI)
    assert seen is not None
    assert [f"{each.at:%m-%d %H:%M}" for each in seen.times] == ["12-21 09:00", "12-22 09:00", "12-23 09:20"]
    later = [asked[0], asked[1], Asked(asked[1].at + timedelta(hours=1), went_well=True), asked[3]]
    assert rhythm(later, KARACHI) is None
