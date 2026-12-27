"""Runs the app against the fakes, to look at it in a browser: python -m tests.demo

Opening the sign-in page of the fake Plex counts as signing in there. Go back afterwards.
"""

import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

from tests.fakes import plex
from tests.fakes.base import Request, Response
from tests.harness import Clock, Tourtape

ARTISTS = ["Sample Band", "The Made-up Quartet With a Remarkably Long Name", "Paper Lanterns"]


class DemoPlexTv(plex.FakePlexTv):
    def handle(self, request: Request) -> Response:
        if request.path != "/auth":
            return super().handle(request)
        for pin in self.pins.values():
            pin["authToken"] = "made-up-account-token"
        return Response(200, b"<h1>Signed in to the fake Plex. Go back.</h1>", "text/html")


def main() -> None:
    plex_tv, server = DemoPlexTv(), plex.FakePlexServer()
    for name in ARTISTS:
        server.add_artist(name)
    server.add_artist("Unmatched Trio", mbid=None, picture=False)
    plex_tv.offer(server)
    with tempfile.TemporaryDirectory() as folder:
        clock = Clock(Path(folder) / "clock")
        app = Tourtape(Path(folder), clock, dict.fromkeys(plex.SERVICES, plex_tv.url))
        app.start()
        print(f"Tourtape is at {app.url} (Ctrl+C stops it)", flush=True)
        try:
            while True:
                clock.set(datetime.now(UTC))
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
        finally:
            app.stop()


if __name__ == "__main__":
    main()
