"""Fake MusicBrainz. The shapes follow answers of the real one; every value is made up."""

import re
from uuid import NAMESPACE_URL, uuid5

import pytest

from tests.fakes.base import FakeService, Request, Response


class FakeMusicBrainz(FakeService):
    def __init__(self):
        self.albums: list[dict] = []
        self.busy = 0  # So many requests are turned away.
        super().__init__()

    def add_album(
        self,
        artist,
        title: str,
        songs: list[str],
        released: str = "1997-05-21",
        *,
        type: str = "Album",
        secondary: tuple[str, ...] = (),
        about: str = "",
        editions: int = 1,
        with_songs: int | None = None,
        status: str = "Official",
        credited: tuple = (),
    ) -> str:
        """`about` is what tells its recordings apart, such as "live, 2011-07-04". Only
        `with_songs` of the editions have the songs. `credited` are further artists of the album.
        Returns its MusicBrainz ID."""
        mbid = str(uuid5(NAMESPACE_URL, f"{artist.mbid} {title} {len(self.albums)}"))
        self.albums.append(
            {
                "id": mbid,
                "artist": artist.mbid,
                "credited": [artist.mbid, *(other.mbid for other in credited)],
                "title": title,
                "songs": songs,
                "type": type,
                "secondary": list(secondary),
                "released": released,
                "about": about,
                "editions": [
                    {"id": str(uuid5(NAMESPACE_URL, f"{mbid} {n}")), "status": status}
                    for n in range(editions)
                ],
                "with_songs": editions if with_songs is None else with_songs,
            }
        )
        return mbid

    @property
    def searched(self) -> list[str]:
        """The songs that were looked for."""
        found = [re.search(r'recording:"(.*?)" AND', r.query["query"]) for r in self.requests]
        return list(dict.fromkeys(match[1] for match in found if match))

    def handle(self, request: Request) -> Response:
        assert request.method == "GET"
        assert request.query["fmt"] == "json"
        if self.busy:
            self.busy -= 1
            return Response.json({"error": "The MusicBrainz web server is currently busy."}, 503)
        query = request.query["query"]
        if request.path == "/ws/2/release-group":
            wanted = [album for album in self.albums if album["id"] in query]
            rows = [self._group(album) | {"releases": album["editions"]} for album in wanted]
            return Response.json({"count": len(rows), "release-groups": rows})
        assert request.path == "/ws/2/recording"
        song, artist = re.match(r'recording:"(.*)" AND arid:(\S+) AND', query).groups()
        words = _words(song.replace('\\"', '"'))
        rows = [
            {
                "id": str(uuid5(NAMESPACE_URL, f"{album['id']} {title}")),
                "title": title,
                "video": None,
                "disambiguation": album["about"],
                "releases": [
                    {
                        **edition,
                        "title": album["title"],
                        "artist-credit": [{"artist": {"id": id}} for id in album["credited"]],
                        "release-group": self._group(album),
                    }
                    for edition in album["editions"][: album["with_songs"]]
                ],
            }
            for album in self.albums
            for title in album["songs"]
            if album["artist"].lower() == artist
            and words in _words(title)
            and not ("NOT comment:live" in query and "live" in album["about"])
        ]
        return Response.json({"count": len(rows), "recordings": rows})

    @staticmethod
    def _group(album: dict) -> dict:
        row = {"id": album["id"], "title": album["title"], "primary-type": album["type"]}
        if album["secondary"]:  # Left out if there are none.
            row["secondary-types"] = album["secondary"]
        return row | {"first-release-date": album["released"]}


def _words(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.lower()))


@pytest.fixture
def musicbrainz():
    fake = FakeMusicBrainz()
    yield fake
    fake.close()


SERVICES = {"musicbrainz": "musicbrainz"}
