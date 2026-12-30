"""When scheduled checks run: every so many days or weeks, at a time in the server's time zone.

A time that the clock skips in spring counts as if it hadn't been skipped, so 02:30 is then
03:30. A time that comes twice in autumn counts once, the first time.
"""

import logging
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta, tzinfo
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


@dataclass(frozen=True)
class Schedule:
    """Until the user chooses: every day at 04:00."""

    on: bool = True
    every: int = 1
    weeks: bool = False  # Otherwise days.
    weekday: int = 0  # Only used for weeks. 0 is Monday.
    at: time = time(4)
    first: date = date(2026, 1, 5)  # The days of all checks are counted from this one.

    def is_like(self, other: Schedule) -> bool:
        """Whether the user chose the same, no matter when."""
        mine, others = (
            (it.on, it.every, it.weeks, it.weekday if it.weeks else None, it.at)
            for it in (self, other)
        )
        return mine == others

    def starting(self, now: datetime, zone: tzinfo) -> Schedule:
        """Counted from the next day on which it fits."""
        today = now.astimezone(zone).date()
        days = (today + timedelta(number) for number in range(9))
        first = next(
            day
            for day in days
            if (not self.weeks or day.weekday() == self.weekday) and self._on(day, zone) > now
        )
        return replace(self, first=first)

    def last_before(self, now: datetime, zone: tzinfo) -> datetime:
        """The last moment, not after now, at which a check was planned."""
        return max(moment for moment in self._around(now, zone) if moment <= now)

    def next_after(self, now: datetime, zone: tzinfo) -> datetime:
        return min(moment for moment in self._around(now, zone) if moment > now)

    def _around(self, now: datetime, zone: tzinfo) -> Iterator[datetime]:
        step = timedelta(weeks=self.every) if self.weeks else timedelta(days=self.every)
        steps = (now.astimezone(zone).date() - self.first) // step
        for number in range(steps - 2, steps + 3):
            yield self._on(self.first + number * step, zone)

    def _on(self, day: date, zone: tzinfo) -> datetime:
        return datetime.combine(day, self.at, zone).astimezone(UTC)
