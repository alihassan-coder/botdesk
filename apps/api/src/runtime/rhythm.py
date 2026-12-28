"""Whether somebody asks for the same thing at the same time, again and again (ADR 0065): every working day, every day
or every week, by the clock and the calendar where they are. No database here, and no guess: too few times, or times
too far apart, are no rhythm. Asking three times in one afternoon isn't one either."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

DAYS_LOOKED_AT = 4  # the last four working days, or days, with this one
LEAST_DAYS = 3  # on so many of them
LEAST_WEEKS = 3  # running, on the same weekday
MOST_APART = 3 * 60  # minutes, by the clock
AT_ONCE = timedelta(minutes=30)  # asked again within this, it's still the same time
HALF_AN_HOUR = 30


@dataclass(frozen=True)
class Asked:
    """One time somebody asked for it."""

    at: datetime
    went_well: bool = True


@dataclass(frozen=True)
class Rhythm:
    cron: str
    times: tuple[Asked, ...]  # that show it, the oldest first: one for each day


def rhythm(asked: Sequence[Asked], zone: ZoneInfo) -> Rhythm | None:
    """The rhythm that the last of these times is part of. `asked`: the oldest first."""
    times = _once_each([replace(each, at=each.at.astimezone(zone)) for each in asked])
    if not times:
        return None
    today = times[-1].at.date()
    every_day = _together(times, [today - timedelta(days=back) for back in range(DAYS_LOOKED_AT)], LEAST_DAYS)
    if every_day and any(_is_weekend(each.at.date()) for each in every_day):
        return _at_their_time(every_day, "* * *")
    if working_days := _together(times, _working_days_until(today), LEAST_DAYS):
        return _at_their_time(working_days, "* * 1-5")
    if weeks := _together(times, [today - timedelta(weeks=back) for back in range(LEAST_WEEKS)], LEAST_WEEKS):
        return _at_their_time(weeks, f"* * {today.isoweekday() % 7}")
    return None


def _once_each(asked: Sequence[Asked]) -> list[Asked]:
    """Asked again at once, because it went wrong or wasn't what they meant, it's one time: it went as the last did."""
    times: list[Asked] = []
    before: datetime | None = None
    for each in asked:
        if before is not None and each.at - before <= AT_ONCE:
            times[-1] = replace(times[-1], went_well=each.went_well)
        else:
            times.append(each)
        before = each.at
    return times


def _working_days_until(today: date) -> list[date]:
    """The last working days, this one included. None when it isn't one."""
    if _is_weekend(today):
        return []
    days = (today - timedelta(days=back) for back in range(DAYS_LOOKED_AT + 2))
    return [day for day in days if not _is_weekend(day)][:DAYS_LOOKED_AT]


def _together(times: Sequence[Asked], days: Collection[date], least: int) -> list[Asked] | None:
    """The first time on each of these days, when enough of them were asked at about the hour of the last one. All that
    was asked then has to have gone well."""
    now = _clock(times[-1])
    here = [each for each in times if each.at.date() in days]
    best: dict[date, list[Asked]] = {}
    for start in sorted({_clock(each) for each in here if 0 <= now - _clock(each) <= MOST_APART}):
        by_day: dict[date, list[Asked]] = {}
        for each in here:
            if start <= _clock(each) <= start + MOST_APART:
                by_day.setdefault(each.at.date(), []).append(each)
        best = max(best, by_day, key=len)
    if len(best) < least or not all(each.went_well for asked in best.values() for each in asked):
        return None
    return [asked[0] for _, asked in sorted(best.items())]


def _at_their_time(times: Sequence[Asked], days: str) -> Rhythm:
    """The earliest of their times, so that it's done when they'd ask, rounded down to the half hour."""
    earliest = min(map(_clock, times))
    hour, minute = divmod(earliest - earliest % HALF_AN_HOUR, 60)
    return Rhythm(cron=f"{minute} {hour} {days}", times=tuple(times))


def _clock(asked: Asked) -> int:
    return asked.at.hour * 60 + asked.at.minute


def _is_weekend(day: date) -> bool:
    return day.isoweekday() > 5
