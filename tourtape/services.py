"""What the pages work with. One of each exists while the app runs."""

from dataclasses import dataclass

from tourtape.access import Access
from tourtape.database import Database
from tourtape.library import Library
from tourtape.media_server import MediaServer
from tourtape.runtime import Clock


@dataclass(frozen=True)
class Services:
    clock: Clock
    database: Database
    media_server: MediaServer
    library: Library
    access: Access
