"""Puts the app together."""

import os
import threading
import uuid
from pathlib import Path

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Mount
from starlette.staticfiles import StaticFiles

from tourtape import logs, pages, settings
from tourtape.access import Access
from tourtape.album_arrivals import AlbumArrivals
from tourtape.album_searches import AlbumSearches
from tourtape.albums import Albums
from tourtape.checks import Checks
from tourtape.database import Database
from tourtape.library import Library
from tourtape.lidarr import Lidarr
from tourtape.media_server.plex import Plex
from tourtape.musicbrainz import MusicBrainz
from tourtape.playlists import Playlists
from tourtape.releases import Releases
from tourtape.runtime import Runtime
from tourtape.schedule import server_time_zone
from tourtape.security import Protection
from tourtape.services import Services
from tourtape.setlistfm import SetlistFm
from tourtape.tracking import Tracking


def create_app(runtime: Runtime) -> Starlette:
    kept_logs = logs.install()
    database = Database(runtime.data_dir / "tourtape.db", runtime.migrations_dir)
    with database.read() as conn:
        settings.learn_secrets(conn)
    media_server = Plex(runtime, _installation_id(database))
    setlistfm = SetlistFm(runtime, database)
    library = Library(database, media_server, runtime.clock, runtime.data_dir / "pictures")
    wake = threading.Event()
    time_zone = server_time_zone(os.environ)
    playlists = Playlists(database, library, media_server, runtime.clock, wake)
    tracking = Tracking(database, setlistfm, playlists, runtime.clock, wake)
    lidarr = Lidarr(runtime, database)
    albums = Albums(database, lidarr, MusicBrainz(runtime), runtime.clock, wake)
    searches = AlbumSearches(database, lidarr, runtime.clock, albums.ask_again)
    arrivals = AlbumArrivals(database, lidarr, library, playlists, runtime.clock, albums.ask_again)
    releases = Releases(runtime, database)
    routes, sidebar = pages.discover()
    access = Access(database, runtime.clock)
    static = StaticFiles(directory=Path(__file__).parent / "static")
    app = Starlette(
        routes=[*routes, Mount("/static", static, name="static")],
        middleware=[Middleware(Protection, access=access, host_names=runtime.host_names)],
        exception_handlers={404: _no_such_page},
    )
    app.state.sidebar = sidebar
    app.state.services = Services(
        clock=runtime.clock,
        database=database,
        media_server=media_server,
        library=library,
        setlistfm=setlistfm,
        playlists=playlists,
        tracking=tracking,
        lidarr=lidarr,
        albums=albums,
        checks=Checks(
            database,
            library,
            tracking,
            playlists,
            albums,
            searches,
            arrivals,
            releases,
            runtime.clock,
            time_zone,
            wake,
        ),
        releases=releases,
        logs=kept_logs,
        access=access,
    )
    return app


def _no_such_page(request: Request, _: Exception) -> Response:
    return pages.not_found(request, "Tourtape has no page at this address.")


def _installation_id(database: Database) -> str:
    """How outside services recognise this Tourtape. Made once and kept."""
    with database.write() as conn:
        if not (known := settings.get(conn, "installation_id")):
            known = str(uuid.uuid4())
            settings.put(conn, "installation_id", known)
    return known
