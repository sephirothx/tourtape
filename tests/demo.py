"""Runs the app against the fakes, to look at it in a browser: python -m tests.demo

It begins with the setup wizard. Opening the sign-in page of the fake Plex counts as signing in
there. Go back afterwards.
The setlist.fm key is "made-up-key". Lidarr's address is printed, and its key is
"made-up-lidarr-key".
"""

import tempfile
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from tests.fakes import lidarr, musicbrainz, plex, setlistfm
from tests.fakes.base import Request, Response
from tests.harness import Clock, Tourtape

ARTISTS = ["Sample Band", "The Made-up Quartet With a Remarkably Long Name", "Paper Lanterns"]


LONG_TOUR = "The Farewell Tour of All Farewell Tours, Presented by Llanfairpwllgwyngyllgogerychwyrn"

SONGS = [
    "First Light",
    "The Long Way Around the Mountain Without a Map",
    "Paper Boats",
    "Harbour",
    setlistfm.song("Borrowed Tune", cover="The Original Artist"),
    "Slow Machine",
    "Nightjar",
    setlistfm.song("Shared Name", cover="The Namesakes", by_name=True),
    setlistfm.song("An Old Tune", cover="A Singer Whom Nobody Has"),
    setlistfm.song("Another Name", cover="The Namesakes", by_name=True),
]


class DemoPlexTv(plex.FakePlexTv):
    def handle(self, request: Request) -> Response:
        if request.path != "/auth":
            return super().handle(request)
        for pin in self.pins.values():
            pin["authToken"] = "made-up-account-token"
        return Response(200, b"<h1>Signed in to the fake Plex. Go back.</h1>", "text/html")


def add_shows(fake: setlistfm.FakeSetlistFm, touring, resting, unnamed) -> None:
    """One artist on tour, one whose tour has ended, and one whose shows have no tour name."""
    today = datetime.now(UTC).date()
    for number in range(31):
        day = (today - timedelta(days=2 * number + 1)).isoformat()
        songs = [setlistfm.song("Intro", tape=True), *SONGS]
        if number % 5 == 0:
            songs[3] = "A Rare One"
        songs[4:4] = ["Drum Solo", "Rooftops / Slow Machine"]
        fake.add_show(touring, day, songs, ["One More", "Goodnight"], tour="Sample World Tour")
        fake.add_show(unnamed, day, SONGS, tour=None)
    fake.add_show(resting, date(today.year - 2, 5, 1).isoformat(), SONGS, tour=LONG_TOUR)


def add_albums(fake: lidarr.FakeLidarr, touring, unmonitored) -> None:
    artist = fake.add_artist(touring)
    fake.add_album(artist, "Sample Album", [SONGS[1], "One More"])
    fake.add_album(artist, "A Night Out", ["A Rare One"], secondary=("Live",), monitored=True)
    other = fake.add_artist(unmonitored, monitored=False)
    fake.add_album(other, f"Everything From {LONG_TOUR}", ["Nightjar", "Paper Boats"])


def add_unlisted_album(fake: musicbrainz.FakeMusicBrainz, albums: lidarr.FakeLidarr) -> None:
    """One by an original artist whom Lidarr doesn't have."""
    cover = SONGS[8]["cover"]
    singer = SimpleNamespace(name=cover["name"], mbid=cover["mbid"])
    title = "All of the Old Tunes"
    mbid = fake.add_album(singer, title, [SONGS[8]["name"]], secondary=("Compilation",))
    albums.can_find(singer, mbid, title)


def main() -> None:
    plex_tv, server = DemoPlexTv(), plex.FakePlexServer()
    artists = [server.add_artist(name) for name in ARTISTS]
    for title in ["First Light", "Paper Boats", "Harbour", "Nightjar", "Goodnight"]:
        server.add_track(artists[0], title)
    server.add_track(artists[0], "SLOW MACHINE (Live)", album="A Night at the Sample Hall")
    original = server.add_artist("The Original Artist", SONGS[4]["cover"]["mbid"])
    server.add_track(
        original, "Borrowed Tune", album="Songs of the Remarkably Long Album Title, Volume One"
    )
    for albums in (
        ["Early Days", "The Second One", "Third", "Fourth"],
        ["A Quite Different Thing"],
    ):
        namesake = server.add_artist("The Namesakes")
        for album in albums:
            server.add_track(namesake, "Shared Name", album=album)
    server.add_artist("Quiet Duo")
    server.add_artist("Unmatched Trio", mbid=None, picture=False)
    plex_tv.offer(server)
    with tempfile.TemporaryDirectory() as folder:
        clock = Clock(Path(folder) / "clock")
        shows = setlistfm.FakeSetlistFm(clock)
        add_shows(shows, *artists)
        albums = lidarr.FakeLidarr()
        add_albums(albums, artists[0], artists[1])
        unlisted = musicbrainz.FakeMusicBrainz()
        add_unlisted_album(unlisted, albums)
        urls = dict.fromkeys(plex.SERVICES, plex_tv.url)
        urls |= {"setlistfm": shows.url, "musicbrainz": unlisted.url}
        app = Tourtape(Path(folder), clock, urls)
        app.start()
        print(f"Tourtape is at {app.url} (Ctrl+C stops it), Lidarr at {albums.url}", flush=True)
        try:
            while True:
                clock.set(datetime.now(UTC))
                time.sleep(0.1)
        except KeyboardInterrupt:
            pass
        finally:
            app.stop()


if __name__ == "__main__":
    main()
