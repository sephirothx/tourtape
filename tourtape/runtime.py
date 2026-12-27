"""What differs between a normal start and a test: the clock, the data folder, the outside."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol


class Clock(Protocol):
    def now(self) -> datetime: ...


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


@dataclass
class Runtime:
    data_dir: Path
    clock: Clock = field(default_factory=SystemClock)
    timeout_seconds: float = 15  # For each wait on an outside service.
    service_urls: Mapping[str, str] = field(default_factory=dict)  # Only tests fill this.
    migrations_dir: Path = Path(__file__).parent / "migrations"

    def service_url(self, name: str, default: str) -> str:
        """The address of an outside service. Always ask here, so that tests can replace it."""
        return self.service_urls.get(name, default)
