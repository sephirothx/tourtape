"""The tour playlists: one for each tracked artist's latest tour.

A rebuild brings one playlist up to date from the stored songs and the library as it is now. It
never asks setlist.fm. It is asked for by setting `rebuild_request` in the database, so a restart
loses nothing. checks.py decides when each one is done.
"""

import json
import logging
import secrets
import sqlite3
import threading
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import cache
from typing import Any

from tourtape import (
    entries,
    originals,
    playlist_choices,
    results,
    solos,
    song_choices,
    tour_statistics,
)
from tourtape.database import Database
from tourtape.library import Chosen, Library
from tourtape.matching import Match, match
from tourtape.media_server import (
    Connection,
    Link,
    MediaServer,
    MediaServerError,
    Playlist,
    SignInNeeded,
    Track,
    Unreachable,
)
from tourtape.runtime import Clock
from tourtape.tours import SongId

log = logging.getLogger(__name__)

TRY_AGAIN_AFTER = timedelta(minutes=15)
REACHED_FOR = timedelta(minutes=5)
# After this, a playlist whose creation was never confirmed isn't being created any more.
LONGEST_CREATION = timedelta(minutes=2)


class StillCreating(Unreachable):
    def __init__(self, media_server: str) -> None:
        super().__init__(
            f"{media_server} didn't confirm the new tour playlist and may still be making it, "
            "so Tourtape waits a moment."
        )


@dataclass(frozen=True)
class Trouble:
    message: str
    sign_in_needed: bool
    since: datetime
    until: datetime  # When Tourtape tries again.

    def is_over(self, now: datetime) -> bool:
        # Before `since` means that the clock was set back.
        return not self.since <= now < self.until


@dataclass(frozen=True)
class _Job:
    key: str  # Under which a failure is remembered: the artist's MusicBrainz ID for a request.
    artist: str
    request: str | None
    tour_id: int | None  # Only of a playlist that was left behind.


@dataclass(frozen=True)
class Recording:
    """The recording of a song that was found in the library."""

    album: str | None
    by_original_artist: bool
    title: str | None  # None if an older version of Tourtape found it.
    chosen: bool  # By the user.
    recorded_by: str | None  # Of a chosen one, if not the artist on tour.


@dataclass(frozen=True)
class Shown:
    """What the tour page shows about the tour playlist."""

    waiting: bool  # For a rebuild.
    trouble: Trouble | None  # Why the last attempt failed.
    links: list[Link]  # Where to open the playlist. Empty if there is none.
    in_library: dict[SongId, bool]  # Without the songs that weren't looked for yet.
    recordings: dict[SongId, Recording]  # Of the songs that are in the library.
    ignored: tuple[SongId, ...]  # Whatever tour they were ignored on.
    other_songs_left_out: bool  # When the songs were last looked for, by the user's choice.
    originals: dict[SongId, originals.Question]  # Of covers whose original artist isn't certain.


class Playlists:
    def __init__(
        self,
        database: Database,
        library: Library,
        media_server: MediaServer,
        clock: Clock,
        wake: threading.Event,
    ):
        self._database = database
        self._library = library
        self._media_server = media_server
        self._clock = clock
        self._reached: tuple[Chosen, datetime] | None = None  # Only for the checks' thread.
        self._wake = wake  # Set when there may be something new to do.
        self._lock = threading.Lock()  # Guards the fields below.
        self._trouble: Trouble | None = None  # It stops all rebuilds.
        self._failed: dict[str, Trouble] = {}  # It stops one artist's, by MusicBrainz ID.

    # Asking for a rebuild

    def ask(self, conn: sqlite3.Connection, mbid: str | None = None) -> None:
        """Asks for the rebuild of a tracked artist's tour playlist, or of all of them.

        Call `go_on` once this is committed.
        """
        conn.execute(
            "UPDATE tracked_artists SET rebuild_request = lower(hex(randomblob(8)))"
            " WHERE mbid = ifnull(?, mbid)"
            " AND mbid IN (SELECT artist_mbid FROM tours WHERE latest = 1)",
            [mbid],
        )

    def go_on(self, mbid: str | None = None) -> None:
        """Does now what was asked for, even if it failed a moment ago. Returns at once."""
        with self._lock:
            self._trouble = None
            if mbid:
                self._failed.pop(mbid, None)
            else:
                self._failed.clear()
        self._wake.set()

    # What the pages show

    def show(self, mbid: str) -> Shown:
        # Asked for first: if a rebuild ends right after this, the page asks once more.
        with self._lock:
            trouble = self._trouble or self._failed.get(mbid)
        chosen = self._library.chosen()
        with self._database.read() as conn:
            waiting = _request(conn, mbid) is not None
            tour = _latest_tour(conn, mbid)
            if not tour:
                return Shown(False, None, [], {}, {}, (), False, {})
            looked_for = _recordings(conn, tour["id"])
            kept = chosen and _remembered(conn, tour["id"], chosen.connection)
            questions = _questions(conn, mbid, looked_for)
            choices = song_choices.of(conn, mbid)
        links = []
        if kept and kept["playlist_id"]:
            links = self._media_server.playlist_links(chosen.connection, _playlist(kept))
        return Shown(
            waiting=waiting,
            trouble=trouble if waiting else None,
            links=links,
            in_library={song: found is not None for song, found in looked_for.items()},
            recordings={song: found for song, found in looked_for.items() if found},
            ignored=tuple(song for song, choice in choices.items() if choice.ignored),
            other_songs_left_out=_leaves_out(_made_with(tour)),
            originals=questions,
        )

    def in_library(self) -> dict[str, dict[SongId, bool]]:
        """The same as `Shown.in_library`, for the latest tour of every artist."""
        found: dict[str, dict[SongId, bool]] = {}
        with self._database.read() as conn:
            for row in conn.execute(
                "SELECT tours.artist_mbid, matches.* FROM matches"
                " JOIN tours ON tours.id = matches.tour_id WHERE tours.latest = 1"
            ):
                songs = found.setdefault(row["artist_mbid"], {})
                songs[_song_id(row)] = row["track_id"] is not None
        return found

    def names(self) -> dict[tuple[str, str], str]:
        """The names of the playlists on the chosen server, by the artist's MusicBrainz ID and
        the tour label."""
        chosen = self._library.chosen()
        if not chosen:
            return {}
        with self._database.read() as conn:
            rows = conn.execute(
                "SELECT tours.artist_mbid, tours.label, tour_playlists.name FROM tour_playlists"
                " JOIN tours ON tours.id = tour_playlists.tour_id"
                " WHERE server_id = ? AND account_id = ? AND playlist_id IS NOT NULL",
                [chosen.connection.server_id, chosen.connection.account.id],
            )
            return {(row["artist_mbid"], row["label"]): row["name"] for row in rows}

    # Rebuilding. Only the thread of the checks does this (see checks.py).

    def _rebuild(self, chosen: Chosen, tour: sqlite3.Row, *, left_behind: bool) -> None:
        """Rebuilds the playlist of a tour. If it was left behind unfinished, because there is a
        newer tour or the artist isn't tracked any more, it is finished but never created.

        `chosen` comes from `Library.reach`. Raises MediaServerError; the playlist then
        still has songs, and the next rebuild puts it right.
        """
        with self._database.read() as conn:
            choices = playlist_choices.chosen(conn)
            decided = song_choices.of(conn, tour["artist_mbid"])
            nobodies = originals.nobodies(conn)
            rows = conn.execute(
                "SELECT * FROM tour_songs WHERE tour_id = ? ORDER BY number", [tour["id"]]
            ).fetchall()
        played = [_song_id(row) for row in rows]
        songs = [_song_id(row) for row in rows if row["typical"] or not _leaves_out(choices)]
        mbid = tour["artist_mbid"]

        @cache  # An artist can be needed several times, also the one who played the songs.
        def tracks_of(artist: str) -> list[Track]:
            return self._library.tracks(chosen, artist)

        by_name: dict[str, originals.Found] = {}

        def original_of(song: SongId) -> str | None:
            if song.original_artist_mbid or not song.original_artist:
                return song.original_artist_mbid
            name = originals.comparable(song.original_artist)
            if name not in by_name:
                with self._database.read() as conn:
                    by_name[name] = originals.look_up(conn, song.original_artist)
            return by_name[name].artist

        own_tracks = tracks_of(mbid)
        titles = {track.title for track in own_tracks}
        # A solo that left the library is no song any more, so it isn't missing either.
        songs = [song for song in songs if song.title in titles or not song.is_solo]
        songs = [song for song in songs if song not in decided or not decided[song].ignored]
        picks = {song: choice.picked for song, choice in decided.items() if choice.picked}
        albums = tour_statistics.look_up(played, mbid, own_tracks, picks, nobodies)
        matches = match(
            songs,
            own_tracks,
            original_of,
            tracks_of,
            use_originals=choices["covers"] == "original",
            latest=choices["version"] == "latest",
        )
        # These go on top. What was found without them can be a better match.
        picked = {
            song: self._picked(
                chosen, mbid, picks[song], tracks_of, latest=choices["version"] == "latest"
            )
            for song in songs
            if song in picks
        }

        def there_now(song: SongId) -> list[Track]:
            """All that could be found for the song now, even with other settings."""
            artists = [original_of(song)]
            if (name := originals.comparable(song.original_artist)) in by_name:
                artists += [candidate.key for candidate in by_name[name].candidates]
            return [*own_tracks, *(t for a in artists if a for t in tracks_of(a))]

        there = {song: there_now(song) for song in picked if decided[song].known is None}
        candidates = {
            name: [originals.with_albums(c, tracks_of(c.key)) for c in found.candidates]
            for name, found in by_name.items()
        }
        chosen_originals = {name: found.choice for name, found in by_name.items()}
        made_with = json.dumps({**choices, "originals": chosen_originals})
        with self._database.write() as conn:
            self._library.require(conn, chosen)  # What was found says nothing about another one.
            for name, found in candidates.items():
                originals.remember(conn, name, found)
            if not left_behind:
                solos.look_up(conn, mbid, titles)
            before = _recordings(conn, tour["id"])
            matches, by_choice = _with_choices(
                conn,
                mbid,
                matches,
                picked,
                there,
                choices["better-matches"],
                left_behind,
                self._clock.now(),
            )
            decided_now = song_choices.of(conn, mbid)
            picks_now = {
                song: choice.picked for song, choice in decided_now.items() if choice.picked
            }
            if picks_now != picks:  # Such as after a better match was used.
                albums = tour_statistics.look_up(played, mbid, own_tracks, picks_now, nobodies)
            by_choice |= _chosen_before(conn, tour["id"]) - decided_now.keys()
            # Chosen meanwhile, so another rebuild follows. Until then nothing was found for it.
            by_choice |= {
                song
                for song, choice in decided_now.items()
                if choice.picked and (song not in decided or decided[song].picked != choice.picked)
            }
            ignored_before = {song for song, choice in decided.items() if choice.ignored}
            ignored_now = {song for song, choice in decided_now.items() if choice.ignored}
            if not left_behind and any(matches.get(song) for song in ignored_now):
                self.ask(conn, mbid)  # Ignored just when it arrived, and this one still adds it.
            # What the user ignored meanwhile, or took back, stays as they see it.
            to_save = {s: found for s, found in matches.items() if found or s not in ignored_now}
            for song in ignored_before - ignored_now:
                if song in before and song not in matches:
                    to_save[song] = None
            _save_matches(conn, tour["id"], to_save, picked.keys() & decided_now.keys())
            tour_statistics.save(conn, tour["id"], albums)
            conn.execute("UPDATE tours SET made_with = ? WHERE id = ?", [made_with, tour["id"]])
            if not left_behind:
                # After another choice about covers or about this original artist, their recording
                # says nothing about the library.
                earlier = _made_with(tour)

                def counts(song: SongId, found: Match | Recording | None) -> bool:
                    if not found or not found.by_original_artist:
                        return found is not None
                    if choices["covers"] != earlier["covers"]:
                        return False
                    if song.original_artist_mbid:
                        return True
                    name, before = originals.comparable(song.original_artist), earlier["originals"]
                    now = by_name.get(name)
                    if now and now.candidates and not now.artist:
                        return False  # The song may still be there, but whose it is isn't clear.
                    return name in before and before[name] == chosen_originals.get(name)

                # Only songs that an earlier rebuild looked for can arrive or go.
                arrived = [
                    s.title
                    for s in songs
                    if counts(s, matches[s])
                    and s in before
                    and not before[s]
                    and s not in by_choice
                ]
                gone = [
                    s.title
                    for s in songs
                    if not matches[s] and counts(s, before.get(s)) and s not in by_choice
                ]
                words = results.about_library(arrived, gone)
                results.tell(conn, self._clock.now(), mbid, words)
        # Two songs can have the same match.
        track_ids = list(dict.fromkeys(found.track.id for found in matches.values() if found))
        # No playlist without songs, and an existing one is never emptied.
        if track_ids or left_behind:
            playlist, created = self._own_playlist(chosen.connection, tour, track_ids, left_behind)
            if playlist and track_ids:
                self._media_server.fill_playlist(
                    chosen.connection,
                    playlist,
                    track_ids,
                    before_change=lambda: self._begin(tour["id"], chosen.connection),
                )
            with self._database.write() as conn:
                # It may have been changed before a restart, and only be confirmed now.
                changed = _end(conn, tour["id"], chosen.connection)
                if changed and not left_behind:
                    words = results.about_playlist(len(track_ids), created=created)
                    results.tell(conn, self._clock.now(), mbid, words)

    def _picked(
        self,
        chosen: Chosen,
        mbid: str,
        picked: song_choices.Picked,
        tracks_of: Callable[[str], list[Track]],
        *,
        latest: bool,
    ) -> Match | None:
        """The track that the user chose or, if it is gone, one with its title by its artist."""
        track = self._library.track(chosen, picked.id) if picked.id else None
        if track and track.guid != picked.guid and track.title != picked.title:
            track = None  # Another one that got the same ID.
        if not track and picked.artist_key:
            title = SongId(picked.title, "", "")
            # On compilations, others can have a song with the same title. Anywhere else the key
            # tells who it is, also after a new name or with a guest.
            theirs = [
                track
                for track in tracks_of(picked.artist_key)
                if not originals.is_nobody(track.album_artist or "")
                or originals.comparable(track.artist or "")
                == originals.comparable(picked.artist or "")
            ]
            # The media server can give the same recording a new ID.
            same = [t for t in theirs if (t.title, t.album) == (picked.title, picked.album)]
            by_title = match(
                [title],
                same or theirs,
                original_of=lambda _: None,
                tracks_of=tracks_of,
                use_originals=False,
                latest=latest,
            )[title]
            track = by_title and by_title.track
        other = None if picked.artist_key == mbid else picked.artist
        return track and Match(track, False, recorded_by=other)

    def _own_playlist(
        self, connection: Connection, tour: sqlite3.Row, track_ids: list[str], left_behind: bool
    ) -> tuple[Playlist | None, bool]:
        """The tour's playlist, and whether it was created now. None if there is none and there
        shouldn't be one."""
        tour_id = tour["id"]
        with self._database.read() as conn:
            kept = _remembered(conn, tour_id, connection)
        playlist = None
        if kept and kept["playlist_id"]:
            playlist = _playlist(kept)
            if not self._media_server.has_playlist(connection, playlist):
                playlist = kept = None  # The user deleted it.
        elif kept:
            # It was being created when the answer got lost, so it may be there. Its first name
            # is unique, which makes it safe to recognise it by that.
            playlist = self._media_server.find_playlist(connection, kept["first_name"])
            if not playlist and self._may_still_be_created(kept["creating_since"]):
                raise StillCreating(self._media_server.name)
        if not playlist and left_behind:
            return None, False
        if not kept:
            with self._database.write() as conn:
                kept = _plan_playlist(conn, tour["artist_mbid"], tour_id, connection)
            if not kept:
                return None, False  # The artist isn't tracked now.
        created = not playlist
        if not playlist:
            with self._database.write() as conn:
                conn.execute(
                    "UPDATE tour_playlists SET creating_since = ? WHERE first_name = ?",
                    [self._clock.now().isoformat(), kept["first_name"]],
                )
            playlist = self._media_server.create_playlist(connection, kept["first_name"], track_ids)
        if not kept["playlist_id"]:
            self._remember(tour_id, connection, playlist, named=False)
        if not kept["named"]:
            self._media_server.rename_playlist(connection, playlist, kept["name"])
            self._remember(tour_id, connection, playlist, named=True)
        return playlist, created

    def _may_still_be_created(self, since: str | None) -> bool:
        if not since:
            return False
        waited = self._clock.now() - datetime.fromisoformat(since)
        return timedelta(0) <= waited < LONGEST_CREATION

    def _begin(self, tour_id: int, connection: Connection) -> None:
        with self._database.write() as conn:
            conn.execute(
                "UPDATE tour_playlists SET unfinished = 1"
                " WHERE tour_id = ? AND server_id = ? AND account_id = ?",
                [tour_id, connection.server_id, connection.account.id],
            )

    def _remember(
        self, tour_id: int, connection: Connection, playlist: Playlist, named: bool
    ) -> None:
        with self._database.write() as conn:
            conn.execute(
                "UPDATE tour_playlists SET playlist_id = ?, playlist_guid = ?, named = ?"
                " WHERE tour_id = ? AND server_id = ? AND account_id = ?",
                [
                    playlist.id,
                    playlist.guid,
                    named,
                    tour_id,
                    connection.server_id,
                    connection.account.id,
                ],
            )

    # What there is to do

    def do_next(self) -> datetime | None:
        """Does one rebuild that was asked for, or finishes one playlist that was left behind.
        If there is none to do now, returns when to look again."""
        now = self._clock.now()
        with self._lock:
            trouble, failed = self._trouble, dict(self._failed)
        if trouble and not trouble.is_over(now):
            return trouble.until
        jobs = self._jobs()
        for job in jobs:
            earlier = failed.get(job.key)
            if not earlier or earlier.is_over(now):
                self._do(job)
                return None
        retries = [failed[job.key].until for job in jobs]
        return min(retries, default=now + timedelta(days=1))

    def do_now(self, mbid: str) -> Trouble | None:
        """Does the rebuild that was asked for this artist, unless there is trouble with the
        media server already."""
        with self._lock:
            if self._trouble and not self._trouble.is_over(self._clock.now()):
                return self._trouble
        # Once more if it is asked for again meanwhile.
        while job := next((job for job in self._jobs() if job.key == mbid), None):
            if trouble := self._do(job):
                return trouble
        return None

    def _jobs(self) -> list[_Job]:
        chosen = self._library.chosen()
        with self._database.read() as conn:
            jobs = [
                _Job(row["mbid"], row["name"], row["rebuild_request"], None)
                for row in conn.execute(
                    "SELECT mbid, name, rebuild_request FROM tracked_artists"
                    " WHERE rebuild_request IS NOT NULL ORDER BY tracked_at, mbid"
                )
            ]
            left_behind = chosen and conn.execute(
                "SELECT tours.id, tours.artist_name FROM tour_playlists"
                " JOIN tours ON tours.id = tour_playlists.tour_id"
                " WHERE unfinished = 1 AND server_id = ? AND account_id = ? AND (latest = 0"
                " OR artist_mbid NOT IN (SELECT mbid FROM tracked_artists)) ORDER BY tours.id",
                [chosen.connection.server_id, chosen.connection.account.id],
            )
            for row in left_behind or ():
                jobs.append(_Job(f"tour {row['id']}", row["artist_name"], None, row["id"]))
        return jobs

    def _reached_lately(self) -> Chosen | None:
        """Looking for the server can take seconds, so not for each artist of a check."""
        if not self._reached or self._library.is_asked():
            return None
        reached, at = self._reached
        now = self._library.chosen()
        same = now and (now.place, now.connection.account) == (
            reached.place,
            reached.connection.account,
        )
        return reached if same and timedelta(0) <= self._clock.now() - at < REACHED_FOR else None

    def _do(self, job: _Job) -> Trouble | None:
        """If it is asked for again meanwhile, it stays to be done."""

        def attempt[R](work: Callable[[], R]) -> R | Trouble:
            try:
                return work()
            except MediaServerError as error:
                log.warning("Could not rebuild the tour playlist of %s: %s", job.artist, error)
                message, sign_in_needed = str(error), isinstance(error, SignInNeeded)
            except Exception:
                log.exception("Could not rebuild the tour playlist of %s", job.artist)
                message, sign_in_needed = "Something went wrong with the tour playlist.", False
            now = self._clock.now()
            return Trouble(message, sign_in_needed, now, now + TRY_AGAIN_AFTER)

        with self._database.read() as conn:
            if job.tour_id:
                tour = conn.execute("SELECT * FROM tours WHERE id = ?", [job.tour_id]).fetchone()
            else:
                tour = _latest_tour(conn, job.key)
        reached = self._reached_lately()
        chosen = reached or attempt(self._library.reach)
        everyones = chosen if isinstance(chosen, Trouble) else None
        result = everyones
        if tour and chosen and not everyones:
            result = attempt(
                lambda: self._rebuild(chosen, tour, left_behind=job.tour_id is not None)
            )
            if reached and isinstance(result, Trouble):
                self._reached = None  # The server may have moved or gone since then.
                return self._do(job)
            if not reached:
                self._reached = chosen, self._clock.now()
        with self._lock:
            with self._database.write() as conn:
                if not job.tour_id and _request(conn, job.key) != job.request:
                    # Asked for again meanwhile, so do it again at once. What that changes comes
                    # after what the user did meanwhile.
                    entries.end(conn, entries.about("tour", job.key))
                    return None
                if not isinstance(result, Trouble):
                    conn.execute(
                        "UPDATE tracked_artists SET rebuild_request = NULL WHERE mbid = ?",
                        [job.key],
                    )
                _keep_outcome(conn, self._clock.now(), job, tour, result, everyones)
            self._trouble = everyones
            if isinstance(result, Trouble) and not everyones:
                self._failed[job.key] = result
            elif not everyones:
                self._failed.pop(job.key, None)
        return result if isinstance(result, Trouble) else None


def _keep_outcome(
    conn: sqlite3.Connection,
    now: datetime,
    job: _Job,
    tour: sqlite3.Row | None,
    result: object,
    everyones: Trouble | None,
) -> None:
    """Has Activity tell that a rebuild failed, unless the check does."""
    rebuild = entries.about("rebuild", job.key)
    entries.end(conn, entries.about("tour", job.key))
    if not everyones:
        entries.end(conn, entries.MEDIA_SERVER)
    if not isinstance(result, Trouble):
        entries.end(conn, rebuild)
    elif not job.tour_id and results.will_tell(conn, job.key):
        pass
    elif everyones:
        message = f"The tour playlists could not be rebuilt. {result.message}"
        entries.fail(conn, now, entries.MEDIA_SERVER, message)
    else:
        message = f"The tour playlist could not be rebuilt. {result.message}"
        mbid = tour["artist_mbid"] if tour else job.key
        entries.fail(conn, now, rebuild, message, mbid, job.artist)


def _request(conn: sqlite3.Connection, mbid: str) -> str | None:
    row = conn.execute(
        "SELECT rebuild_request FROM tracked_artists WHERE mbid = ?", [mbid]
    ).fetchone()
    return row and row["rebuild_request"]


def _latest_tour(conn: sqlite3.Connection, mbid: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM tours WHERE artist_mbid = ? AND latest = 1", [mbid]
    ).fetchone()


def _made_with(tour: sqlite3.Row) -> dict[str, Any]:
    """The choices with which its songs were last looked for. "originals" has those about original
    artists, by name, and None where there was no choice."""
    first = {id: options[0] for id, options in playlist_choices.CHOICES.items()}
    return first | {"originals": {}} | json.loads(tour["made_with"] or "{}")


def _leaves_out(choices: dict[str, str]) -> bool:
    return choices["other-songs"] == "leave_out"


def _song_id(row: sqlite3.Row) -> SongId:
    return SongId(row["title"], row["original_artist"] or "", row["original_artist_mbid"] or "")


def _recordings(conn: sqlite3.Connection, tour_id: int) -> dict[SongId, Recording | None]:
    """What the last rebuild found for each song that it looked for."""
    return {
        _song_id(row): Recording(
            row["album"],
            bool(row["by_original_artist"]),
            row["track_title"],
            bool(row["chosen"]),
            row["recorded_by"],
        )
        if row["track_id"] is not None
        else None
        for row in conn.execute("SELECT * FROM matches WHERE tour_id = ?", [tour_id])
    }


def _questions(
    conn: sqlite3.Connection, mbid: str, looked_for: dict[SongId, Recording | None]
) -> dict[SongId, originals.Question]:
    """For which songs of this artist's tour the user can choose the original artist."""
    if playlist_choices.chosen(conn)["covers"] != "original":
        return {}
    found = {}
    for song, recording in looked_for.items():
        if song.original_artist_mbid or not song.original_artist:
            continue
        if recording and not recording.by_original_artist:
            continue
        if question := originals.question(conn, song.original_artist, mbid):
            found[song] = question
    return found


def _with_choices(
    conn: sqlite3.Connection,
    mbid: str,
    matches: dict[SongId, Match | None],
    picked: dict[SongId, Match | None],
    there: dict[SongId, list[Track]],
    better_matches: str,
    left_behind: bool,
    now: datetime,
) -> tuple[dict[SongId, Match | None], set[SongId]]:
    """The matches with those that the user chose, and the songs whose match changed for that
    reason and not because of the library. `picked` has what was found for each choice, and
    `there` the tracks that are no better matches for the new ones."""
    matches, by_choice = dict(matches), set()
    if not left_behind:
        song_choices.withdraw_offers(conn, mbid)
    # Read again: the user may have answered meanwhile. After a new choice there is a new rebuild.
    choices = song_choices.of(conn, mbid)
    for song, own in picked.items():
        choice, found = choices.get(song), matches[song]
        if not choice or choice.ignored:
            continue
        matches[song] = own
        if left_behind:
            continue
        if choice.known is None:
            by_choice.add(song)
            if song in there:
                song_choices.know(conn, choice, there[song])
        elif found and not choice.knows(found.track) and not (own and own.track == found.track):
            if better_matches == "ask":
                song_choices.offer(conn, choice, found.track)
            elif results.running(conn):  # The setting promises it for the next check.
                song_choices.let_tourtape_decide(conn, mbid, song)
                matches[song] = found
                by_choice.add(song)
                track = found.track
                words = results.about_better_match(song.title, track.title, track.album)
                results.tell(conn, now, mbid, words)
    return matches, by_choice


def _chosen_before(conn: sqlite3.Connection, tour_id: int) -> set[SongId]:
    """The songs whose match, or lack of one, came from a choice at the last rebuild."""
    rows = conn.execute("SELECT * FROM matches WHERE tour_id = ? AND chosen = 1", [tour_id])
    return {_song_id(row) for row in rows}


def _save_matches(
    conn: sqlite3.Connection,
    tour_id: int,
    matches: dict[SongId, Match | None],
    with_choice: Collection[SongId],
) -> None:
    """`with_choice` are the songs for which the user chose a track, even if it is gone."""
    conn.execute("DELETE FROM matches WHERE tour_id = ?", [tour_id])
    conn.executemany(
        "INSERT INTO matches (tour_id, title, original_artist, original_artist_mbid,"
        " track_id, album, track_title, by_original_artist, chosen, recorded_by)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                *(tour_id, *song, found.track.id, found.track.album, found.track.title),
                *(found.by_original_artist, song in with_choice, found.recorded_by),
            )
            if found
            else (tour_id, *song, None, None, None, False, song in with_choice, None)
            for song, found in matches.items()
        ],
    )


def _remembered(
    conn: sqlite3.Connection, tour_id: int, connection: Connection
) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM tour_playlists WHERE tour_id = ? AND server_id = ? AND account_id = ?",
        [tour_id, connection.server_id, connection.account.id],
    ).fetchone()


def _end(conn: sqlite3.Connection, tour_id: int, connection: Connection) -> bool:
    """The playlist is as it should be. Returns whether it was changed for that."""
    ended = conn.execute(
        "UPDATE tour_playlists SET unfinished = 0"
        " WHERE unfinished = 1 AND tour_id = ? AND server_id = ? AND account_id = ?",
        [tour_id, connection.server_id, connection.account.id],
    )
    return ended.rowcount > 0


def _playlist(kept: sqlite3.Row) -> Playlist:
    return Playlist(kept["playlist_id"], kept["playlist_guid"])


def _plan_playlist(
    conn: sqlite3.Connection, mbid: str, tour_id: int, connection: Connection
) -> sqlite3.Row | None:
    """Writes down a playlist before it is created, so that a crash can't make a second one."""
    row = conn.execute(
        "SELECT artist.name, tour.label, tour.first_day"
        " FROM tours tour JOIN tracked_artists artist ON artist.mbid = tour.artist_mbid"
        " WHERE tour.id = ? AND artist.mbid = ?",
        [tour_id, mbid],
    ).fetchone()
    if not row:
        return None
    name = playlist_choices.fill_in(
        playlist_choices.name(conn), row["name"], row["label"], row["first_day"][:4]
    )
    conn.execute(
        "REPLACE INTO tour_playlists (tour_id, server_id, account_id, name, first_name)"
        " VALUES (?, ?, ?, ?, ?)",
        [
            tour_id,
            connection.server_id,
            connection.account.id,
            name,
            f"{name} [Tourtape {secrets.token_hex(8)}]",
        ],
    )
    return _remembered(conn, tour_id, connection)
