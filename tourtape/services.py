"""What the pages work with. One of each exists while the app runs."""

from dataclasses import dataclass

from tourtape.access import Access
from tourtape.checks import Checks
from tourtape.database import Database
from tourtape.library import Library
from tourtape.logs import Logs
from tourtape.media_server import MediaServer
from tourtape.playlists import Playlists
from tourtape.runtime import Clock
from tourtape.setlistfm import SetlistFm
from tourtape.tracking import Tracking


@dataclass(frozen=True)
class Services:
    clock: Clock
    database: Database
    media_server: MediaServer
    library: Library
    setlistfm: SetlistFm
    playlists: Playlists
    tracking: Tracking
    checks: Checks
    logs: Logs
    access: Access
