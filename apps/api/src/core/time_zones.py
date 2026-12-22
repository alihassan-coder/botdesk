"""IANA time zones by name ("Asia/Karachi"), as browsers and routines give them."""

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def time_zone(name: str | None) -> ZoneInfo | None:
    """The zone called `name`, or None when there's no such zone (or no name)."""
    if not name:
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):  # OSError: a folder of zones, like "Asia"
        return None
