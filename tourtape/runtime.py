"""What differs between a normal start and a test: the clock, the data folder, the outside."""

from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event
from typing import Protocol

from tourtape import __version__

SET_BACK = timedelta(minutes=1)  # Less is a small correction, as every computer makes.


class Clock(Protocol):
    def now(self) -> datetime: ...

    def wait_until(self, moment: datetime, wake: Event | None = None) -> None:
        """Waits until this clock shows the moment, until `wake` is set, or until the clock is set
        back."""


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)

    def wait_until(self, moment: datetime, wake: Event | None = None) -> None:
        wake = wake or Event()
        last = self.now()
        while (left := (moment - (now := self.now())).total_seconds()) > 0:
            if now < last - SET_BACK:
                return  # The moment may be from a clock that was days ahead.
            last = now
            # Look again every minute, in case the computer slept or its clock was set.
            if wake.wait(min(left, 60)):
                return


@dataclass
class Runtime:
    data_dir: Path
    clock: Clock = field(default_factory=SystemClock)
    timeout_seconds: float = 15  # For each wait on an outside service.
    service_urls: Mapping[str, str] = field(default_factory=dict)  # Only tests fill this.
    setlistfm_requests_a_day: int = 1440  # What setlist.fm allows a standard key.
    host_names: Collection[str] = ()  # Extra names that Tourtape is reached by.
    version: str = __version__  # Only the pictures of the README show another.
    commit: str = ""  # What the image was built from. Empty without one.
    changes: int = 0  # How many the image has since the release of its version.
    migrations_dir: Path = Path(__file__).parent / "migrations"

    def service_url(self, name: str, default: str) -> str:
        """The address of an outside service. Always ask here, so that tests can replace it."""
        return self.service_urls.get(name, default)
