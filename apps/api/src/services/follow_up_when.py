"""When a follow-up is due (ADR 0054): from what the bot asked for to a moment, in its person's time zone.

"In 3 days" is the same time on the clock three days later, also over a daylight-saving change; minutes and hours
are counted as they pass. A time that doesn't exist (the clock jumps over it) is the same distance later, and one
that comes twice is the first, as routines do (`routine_schedule`)."""

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

SOONEST = timedelta(minutes=5)
FURTHEST = timedelta(days=90)

ONE_OF = "Say when in one way: `at`, `in_minutes`, `in_hours` or `in_days`."
AT_SHAPE = 'Write `at` as a date and a time, like "2026-03-05 09:00".'
UNTIL_SHAPE = 'Write `until` as a date, like "2026-03-06", or a date and a time, like "2026-03-06 17:00".'
TOO_SOON = "That's too soon: a follow-up is at least 5 minutes ahead. It's now {now}."
TOO_FAR = "That's too far ahead: a follow-up is at most 90 days from now."
_ONLY_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class BadTime(ValueError):
    """A sentence for the bot, and the arguments to correct."""

    def __init__(self, message: str, *arguments: str) -> None:
        super().__init__(message)
        self.arguments = arguments


@dataclass(frozen=True)
class When:
    """What the bot asked for: exactly one of these."""

    at: str | None = None
    in_minutes: int | None = None
    in_hours: float | None = None
    in_days: int | None = None

    def due(self, now: datetime, zone: ZoneInfo) -> datetime:
        given = [name for name in ("at", "in_minutes", "in_hours", "in_days") if getattr(self, name) is not None]
        if len(given) != 1:
            raise BadTime(ONE_OF, *(given or ["at"]))
        due = self._moment(now, zone)
        if due < now + SOONEST:
            raise BadTime(TOO_SOON.format(now=in_words(now, zone)), given[0])
        if due > now + FURTHEST:
            raise BadTime(TOO_FAR, given[0])
        return due

    def _moment(self, now: datetime, zone: ZoneInfo) -> datetime:
        if self.at is not None:
            if _ONLY_DATE.match(self.at.strip()):
                raise BadTime(AT_SHAPE, "at")
            return _parsed(self.at, zone, AT_SHAPE, "at")
        try:
            if self.in_days is not None:
                local = now.astimezone(zone).replace(tzinfo=None, fold=0) + timedelta(days=self.in_days)
                return local.replace(tzinfo=zone).astimezone(UTC)
            return now + timedelta(minutes=self.in_minutes or 0, hours=self.in_hours or 0)
        except OverflowError:
            return now + FURTHEST * 2  # refused as too far ahead


def end_of(until: str, now: datetime, zone: ZoneInfo) -> datetime:
    """The end of a chain: a date means to the end of that day."""
    if _ONLY_DATE.match(until.strip()):
        try:
            day = date.fromisoformat(until.strip())
        except ValueError:
            raise BadTime(UNTIL_SHAPE, "until") from None
        end = datetime.combine(day, time(23, 59), tzinfo=zone).astimezone(UTC)
    else:
        end = _parsed(until, zone, UNTIL_SHAPE, "until")
    if end <= now:
        raise BadTime(f"`until` is in the past: it's now {in_words(now, zone)}.", "until")
    if end > now + FURTHEST:
        raise BadTime("`until` is too far ahead: at most 90 days from now.", "until")
    return end


def _parsed(text: str, zone: ZoneInfo, shape: str, argument: str) -> datetime:
    try:
        moment = datetime.fromisoformat(text.strip())
        if moment.tzinfo is None:  # their own clock; with an offset it says so itself
            moment = moment.replace(tzinfo=zone)
        return moment.astimezone(UTC)
    except (ValueError, OverflowError):
        raise BadTime(shape, argument) from None


def in_words(moment: datetime, zone: ZoneInfo) -> str:
    """ "Thursday 5 March 2026, 09:00 in Europe/Berlin"."""
    local = moment.astimezone(zone)
    return f"{local:%A} {local.day} {local:%B %Y}, {local:%H:%M} in {zone.key}"
