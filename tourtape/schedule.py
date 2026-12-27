"""When the daily check runs: at a time of day in the server's time zone.

A time that the clock skips in spring counts as if it hadn't been skipped, so 02:30 is then
03:30. A time that comes twice in autumn counts once, the first time.
"""

import logging
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime, time, timedelta, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo

log = logging.getLogger(__name__)


def server_time_zone(env: Mapping[str, str], system: Path = Path("/etc/localtime")) -> tzinfo:
    """What TZ says, such as Europe/Zurich, or else what the computer is set to."""
    if name := env.get("TZ", "").removeprefix(":"):
        try:
            return ZoneInfo(name)
        except LookupError, OSError, ValueError:
            log.warning("TZ isn't a known time zone such as Europe/Zurich, so UTC is used")
            return UTC
    try:
        with system.open("rb") as file:
            _, found, name = str(system.resolve()).partition("zoneinfo/")
            return ZoneInfo.from_file(file, name if found else "the server's time")
    except OSError, ValueError:
        return UTC


def last_before(now: datetime, at: time, zone: tzinfo) -> datetime:
    """The last moment, not after now, at which the clock showed this time."""
    return max(moment for moment in _around(now, at, zone) if moment <= now)


def next_after(now: datetime, at: time, zone: tzinfo) -> datetime:
    return min(moment for moment in _around(now, at, zone) if moment > now)


def _around(now: datetime, at: time, zone: tzinfo) -> Iterator[datetime]:
    today = now.astimezone(zone).date()
    for days in range(-2, 3):
        yield datetime.combine(today + timedelta(days), at, zone).astimezone(UTC)
