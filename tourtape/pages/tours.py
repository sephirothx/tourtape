"""The tours that Tourtape holds: each artist's latest one, and earlier ones."""

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from tourtape.library import Artist
from tourtape.pages import SidebarEntry, render, services

sidebar = SidebarEntry("Tours", "/tours", icon="tours", position=20)


def show(request: Request) -> Response:
    in_library = {artist.mbid: artist for artist in services(request).library.artists()}
    tours = []
    for held in services(request).tracking.tours():
        artist = in_library.get(held.artist_mbid)
        tours.append(
            {
                "artist": artist or Artist(held.artist_mbid, held.artist_mbid, held.artist, None),
                "status": held,
                # The artist's page shows the latest tour, if there is such a page.
                "has_page": held.latest and (artist is not None or held.tracked),
            }
        )
    return render(request, "tours.html", tours=tours)


routes = [Route("/tours", show)]
