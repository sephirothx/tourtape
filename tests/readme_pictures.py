"""Draws the pictures of the README again: python -m tests.readme_pictures

It runs the app against the fakes and photographs a tour page with Google Chrome. If that isn't
at its usual place on a Mac, name it in CHROME. The same pages give the same files.

The tour is real: Linkin Park's From Zero World Tour. Its first and last day are those that
Wikipedia gives, and how often each song was played is what Linkinpedia counts over 101 shows. The
order is mostly that of 31 January 2025 in Mexico City. The days in between are made up, and so is
which songs are missing.
"""

import os
import subprocess
import tempfile
import threading
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from tests.fakes import lidarr, plex, setlistfm
from tests.fakes.base import Request, Response
from tests.harness import ROOT, Browser, Clock, Tourtape
from tests.steps import built_page, connect_lidarr, connect_plex, enter_key, finish_setup, track

CHROME = os.environ.get("CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
PICTURES = ROOT / "docs" / "pictures"
PHOTO = ROOT / "artwork" / "linkin-park.jpg"

HYBRID_THEORY = ("Hybrid Theory", "2000-10-24")
METEORA = ("Meteora", "2003-03-25")
MINUTES = ("Minutes to Midnight", "2007-05-14")
SUNS = ("A Thousand Suns", "2010-09-13")
LIVING_THINGS = ("Living Things", "2012-06-20")
FROM_ZERO = ("From Zero", "2024-11-15")
MISSING = None

SHOWS = 101
FIRST, LAST = date(2024, 9, 11), date(2026, 6, 30)
SET = [
    ("Somewhere I Belong", 96, METEORA),
    ("Points of Authority", 38, HYBRID_THEORY),
    ("Crawling", 75, HYBRID_THEORY),
    ("Up From the Bottom", 83, FROM_ZERO),
    ("New Divide", 66, MISSING),
    ("Lying From You", 67, METEORA),
    ("The Emptiness Machine", 101, FROM_ZERO),
    ("The Catalyst", 100, SUNS),
    ("Burn It Down", 100, LIVING_THINGS),
    ("Cut the Bridge", 31, FROM_ZERO),
    ("Over Each Other", 54, FROM_ZERO),
    ("Waiting for the End", 99, SUNS),
    ("Castle of Glass", 50, LIVING_THINGS),
    ("Two Faced", 92, FROM_ZERO),
    ("When They Come for Me", 88, SUNS),
    ("From the Inside", 32, METEORA),
    ("Casualty", 29, FROM_ZERO),
    ("One Step Closer", 101, HYBRID_THEORY),
    ("Lost", 101, MISSING),
    ("Breaking the Habit", 27, METEORA),
    ("Good Things Go", 26, FROM_ZERO),
    ("What I've Done", 101, MINUTES),
    ("Overflow", 89, FROM_ZERO),
    ("Numb", 101, METEORA),
    ("In the End", 101, HYBRID_THEORY),
    ("Faint", 101, METEORA),
]
ENCORE = [
    ("Papercut", 101, HYBRID_THEORY),
    ("A Place for My Head", 30, HYBRID_THEORY),
    ("Heavy Is the Crown", 96, FROM_ZERO),
    ("Bleed It Out", 101, MINUTES),
]


class PlexWithPhoto(plex.FakePlexServer):
    def handle(self, request: Request) -> Response:
        answer = super().handle(request)
        if answer.content_type == "image/png":
            return Response(200, PHOTO.read_bytes(), "image/jpeg")
        return answer


def songs_of(show: int, songs: list[tuple]) -> list[str]:
    """Spreads the plays of each song evenly over the shows, and gives those of this one."""
    return [
        title
        for number, (title, plays, _) in enumerate(songs)
        if (show + 7 * number) * plays % SHOWS < plays
    ]


def pages_of(browser: Browser, app: Tourtape) -> type[BaseHTTPRequestHandler]:
    """Passes pages on with the browser's session, which Chrome doesn't have. Below /frame/WIDTH
    they come in a thin frame, as wide as the window whatever their own width. Chrome's window
    can't be as narrow as a phone."""

    class Pages(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path.startswith("/frame/"):
                _, _, width, path = self.path.split("/", 3)
                kind, body = "text/html", FRAME.format(width=width, path=path).encode()
            else:
                answer = browser.http.get(app.url + self.path)
                kind, body = answer.headers.get("content-type", ""), answer.content
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_) -> None:
            pass

    return Pages


FRAME = """<!doctype html>
<style>
  body {{ margin: 0; overflow: hidden; background: #888; }}
  iframe {{ box-sizing: border-box; width: {width}px; border: 1px solid #80808066;
    transform-origin: 0 0; }}
</style>
<iframe src="/{path}"></iframe>
<script>
  const frame = document.querySelector("iframe"), scale = innerWidth / {width};
  frame.style.transform = `scale(${{scale}})`;
  // Chrome makes the window higher just before it takes the picture.
  frame.style.height = `calc(100vh / ${{scale}})`;
</script>"""


def photograph(url: str, name: str, window: tuple[int, int], pixels: int, *options: str) -> None:
    """`pixels` is how wide the picture gets."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
        command = [
            *(CHROME, "--headless=new", "--no-first-run", "--hide-scrollbars"),
            f"--user-data-dir={profile}",
            f"--window-size={window[0]},{window[1]}",
            f"--force-device-scale-factor={pixels / window[0]}",
            "--virtual-time-budget=4000",
            f"--screenshot={PICTURES / name}.png",
            *options,
        ]
        subprocess.run([*command, url], check=True, capture_output=True, timeout=60)


def main() -> None:
    plex_tv, server, albums = plex.FakePlexTv(), PlexWithPhoto(), lidarr.FakeLidarr()
    band = server.add_artist("Linkin Park")
    for title, _, album in SET + ENCORE:
        if album is not MISSING:
            server.add_track(band, title, album=album[0], released=album[1])
    plex_tv.offer(server)
    with tempfile.TemporaryDirectory() as folder:
        clock = Clock(Path(folder) / "clock")
        shows = setlistfm.FakeSetlistFm(clock)
        for show in range(SHOWS):
            day = FIRST + timedelta(days=round(show * (LAST - FIRST).days / (SHOWS - 1)))
            songs, encore = songs_of(show, SET), songs_of(show, ENCORE)
            shows.add_show(band, day.isoformat(), songs, encore, tour="From Zero World Tour")
        urls = dict.fromkeys(plex.SERVICES, plex_tv.url) | {"setlistfm": shows.url}
        app = Tourtape(Path(folder), clock, urls)
        app.version = "0.1.0"  # Always the same, so that a release changes no picture.
        app.start()
        try:
            browser = Browser(app)
            connect_plex(browser, plex_tv)
            enter_key(browser)
            connect_lidarr(browser, albums)
            track(browser, band)
            finish_setup(browser, "password", "made-up-password")
            built_page(browser, band)
            pages = ThreadingHTTPServer(("127.0.0.1", 0), pages_of(browser, app))
            threading.Thread(target=pages.serve_forever, daemon=True).start()
            frame, page = f"http://127.0.0.1:{pages.server_port}/frame", f"artists/{band.mbid}"
            for theme in ("light", "dark"):
                browser.post("/settings/look", theme=theme)
                photograph(f"{frame}/1200/{page}", f"tour-{theme}", (1200, 860), 2400)
                # A finger is the main way to point.
                touch = "--blink-settings=primaryPointerType=2,availablePointerTypes=2"
                photograph(f"{frame}/390/{page}", f"phone-{theme}", (500, 1189), 780, touch)
            pages.shutdown()
        finally:
            app.stop()


if __name__ == "__main__":
    main()
