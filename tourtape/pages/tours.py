"""The tours that Tourtape holds: each artist's latest one, and earlier ones."""

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from tourtape import playlist_choices
from tourtape.library import Artist
from tourtape.pages import SidebarEntry, render, services

sidebar = SidebarEntry("Tours", "/tours", icon="tours", position=20)


def show(request: Request) -> Response:
    in_library = {artist.mbid: artist for artist in services(request).library.artists()}
    names = services(request).playlists.names()
    with services(request).database.read() as conn:
        name = playlist_choices.name(conn)
    tours = []
    for held in services(request).tracking.tours():
        artist = in_library.get(held.artist_mbid)
        tours.append(
            {
                "artist": artist or Artist(held.artist_mbid, held.artist_mbid, held.artist, None),
                "status": held,
                "name": names.get((held.artist_mbid, held.tour.label))
                or playlist_choices.fill_in(
                    name, held.artist, held.tour.label, held.tour.first_day.year
                ),
                # The artist's page shows the latest tour, if there is such a page.
                "has_page": held.latest and (artist is not None or held.tracked),
            }
        )
    return render(request, "tours.html", tours=tours)


routes = [Route("/tours", show)]
