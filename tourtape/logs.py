"""What Tourtape logs: to its output, and the newest entries for the Logs page."""

import logging
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime

from tourtape.redaction import redact

ENTRIES = 500
LONGEST = 5000  # Characters of an entry on the page.


@dataclass(frozen=True)
class Entry:
    at: datetime
    level: str
    text: str


class SafeFormatter(logging.Formatter):
    """Every handler needs it: keys and tokens are removed here, also from tracebacks."""

    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


class Logs(logging.Handler):
    """Keeps the newest entries in memory, since Tourtape started."""

    def __init__(self) -> None:
        super().__init__()
        self.setFormatter(SafeFormatter())
        # It has a line for every request of a browser, and would push out everything else.
        self.addFilter(lambda record: record.name != "uvicorn.access")
        self._entries: deque[Entry] = deque(maxlen=ENTRIES)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            text = self.format(record)
        except Exception:
            self.handleError(record)
            return
        at = datetime.fromtimestamp(record.created, UTC)
        self._entries.append(Entry(at, record.levelname, text))

    def newest_first(self) -> list[Entry]:
        with self.lock:
            entries = list(self._entries)
        # Once more, in case a secret was learned only after it was logged. Shortened after
        # that, as half a secret isn't recognised.
        return [Entry(e.at, e.level, redact(e.text)[:LONGEST]) for e in reversed(entries)]


def install() -> Logs:
    """Sets up logging for the whole process."""
    output = logging.StreamHandler()
    output.setFormatter(SafeFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logs = Logs()
    logging.basicConfig(level=logging.INFO, handlers=[output, logs], force=True)
    # These log every request to an outside service.
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    logging.getLogger("httpcore2").setLevel(logging.WARNING)
    return logs
