"""The albums that Lidarr could add for missing songs, and asking it for them.

An album by the artist on tour comes first. For a cover, one by the original artist comes next,
unless the user counts such covers as missing. Lidarr is asked first. MusicBrainz is asked about
songs that Lidarr lists no album for, because Lidarr leaves out compilations and singles unless
its metadata profile has them, and may not have the artist.

What they know is asked in the background and kept, so no page waits for that. An album is asked
for only after the user confirmed it.
"""

import json
import logging
import secrets
import sqlite3
import threading
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any, NoReturn

from tourtape import (
    matching,
    media_server,
    missing,
    musicbrainz,
    originals,
    playlist_choices,
)
from tourtape.access import Refused
from tourtape.database import Database
from tourtape.lidarr import (
    Album,
    AlbumUnknown,
    Artist,
    Connection,
    Lidarr,
    LidarrError,
    NotUsable,
    Track,
)
from tourtape.missing import MissingSong
from tourtape.musicbrainz import (
    Busy,
    MusicBrainz,
    MusicBrainzError,
    NoAnswerForSong,
    NotWanted,
    NotYet,
)
from tourtape.redaction import redact
from tourtape.runtime import Clock

log = logging.getLogger(__name__)

TRY_AGAIN_AFTER = timedelta(minutes=15)
KEPT = 100  # And all of the last day, as there can be more of them at once.
# After trouble with MusicBrainz. The wait gets longer each time, up to TRY_AGAIN_AFTER.
MUSICBRAINZ_AGAIN_AFTER = timedelta(seconds=30)
# It is often busy, and turns most requests away then. That is no trouble until it goes on for this
# many requests in a row.
BUSY_IS_USUAL = 60
BUSY_FOR_LONG = timedelta(minutes=1)  # The wait from then on.
LOOK_AGAIN_AFTER = timedelta(days=7)  # For an album that MusicBrainz didn't know.


class State(StrEnum):
    OFFERED = "offered"  # The user can ask for it.
    SENDING = "sending"
    SEARCHING = "searching"  # Lidarr accepted a request of the user, or searched already.
    UNSEARCHED = "unsearched"  # Lidarr is set to get it, but a request didn't get further.
    SET = "set"  # Lidarr was already set to get it.
    HAS_SONG = "has_song"


@dataclass(frozen=True)
class Offer:
    """The album that holds a missing song, and how things stand with it."""

    album_id: int | None  # None if Lidarr doesn't have the album yet.
    album_mbid: str
    title: str
    types: str
    released: str | None
    artist_mbid: str  # Whose album it is.
    artist: str
    artist_monitored: bool | None  # None if Lidarr doesn't have the artist.
    state: State
    problem: str | None  # What went wrong with the last request.

    @property
    def can_ask(self) -> bool:
        return self.state in (State.OFFERED, State.UNSEARCHED)


@dataclass(frozen=True)
class Shown:
    """What the Missing page shows about Lidarr."""

    connected: bool
    asks: bool  # Without this, there is nothing else.
    waiting: bool = False  # For answers of Lidarr, soon.
    trouble: str | None = None  # Why there may be no answers.
    search_trouble: str | None = None  # The same about MusicBrainz.
    offers: dict[str, Offer] | None = None  # By the ID of the missing song.
    reasons: dict[str, str] | None = None  # Why a song has no offer, in words, by its ID too.
    unanswered: frozenset[str] = frozenset()  # The songs whose reason is only a failed lookup.


@dataclass(frozen=True)
class AlbumRequest:
    id: int
    asked_at: datetime
    artist_mbid: str
    artist: str
    song: str
    album: str
    state: str
    problem: str | None


class NotSent(Exception):
    """Lidarr was asked to do nothing. The message is meant for the user."""


class AlreadySet(NotSent):
    """Because it gets the album anyway."""


@dataclass(frozen=True)
class _Request:
    """One that is being carried out."""

    number: int
    offer: Offer
    before: str | None  # The state of the last request for the same album.


@dataclass(frozen=True)
class _Trouble:
    message: str
    since: datetime
    lasts: timedelta = TRY_AGAIN_AFTER
    is_usual: bool = False  # Nothing that the user has to know.

    @property
    def until(self) -> datetime:
        return self.since + self.lasts

    def is_over(self, now: datetime) -> bool:
        return not self.since <= now < self.until


@dataclass(frozen=True)
class _Due:
    """An artist to ask Lidarr about, with the missing songs that they may have an album for."""

    mbid: str
    name: str
    songs: tuple[str, ...]


@dataclass(frozen=True)
class _Holder:
    """An artist who may have an album with a missing song."""

    mbid: str
    name: str


@dataclass(frozen=True)
class _Known:
    """What was found out so far."""

    albums: dict[tuple[str, str], sqlite3.Row]  # By the artist and the song, as below.
    answered: dict[str, frozenset[str]]  # The songs that Lidarr was asked about, by the artist.
    looked_up: frozenset[tuple[str, str]]  # For what MusicBrainz doesn't have to be asked now.

    until: datetime  # When this can change by itself.

    def lacks(self, holder: _Holder, song: str) -> bool:
        """Whether Lidarr lists no album."""
        return (holder.mbid, song) not in self.albums and song in self.answered.get(holder.mbid, ())


class Albums:
    def __init__(
        self,
        database: Database,
        lidarr: Lidarr,
        musicbrainz: MusicBrainz,
        clock: Clock,
        wake: threading.Event,
    ):
        self._database = database
        self._lidarr = lidarr
        self._musicbrainz = musicbrainz
        self._clock = clock
        self._wake = wake  # Set when there may be something new to ask.
        self._lock = threading.Lock()  # Guards the fields below.
        self._trouble: _Trouble | None = None  # It stops all asking.
        self._failed: dict[str, _Trouble] = {}  # It stops one artist, by MusicBrainz ID.
        self._search_trouble: _Trouble | None = None  # With MusicBrainz.
        self._search_failures = 0  # In a row.
        self._turned_away = 0  # In a row, because MusicBrainz was busy.
        self._unanswered: dict[tuple[str, str], _Trouble] = {}  # It stops one song, as in _Known.
        self._tried: dict[str, datetime] = {}  # Only for the thread that asks.
        self._searched: dict[tuple[_Holder, str], datetime] = {}  # The same.
        with database.write() as conn:
            if conn.execute("SELECT 1 FROM album_requests WHERE state = 'sending'").fetchone():
                self.ask_again(conn)  # Lidarr may have done it.
            conn.execute(
                "UPDATE album_requests SET state = 'unfinished',"
                " problem = 'Tourtape was stopped before Lidarr had answered.'"
                " WHERE state = 'sending'"
            )

    # The connection

    def connect(self, conn: sqlite3.Connection, connection: Connection) -> None:
        """Call `go_on` once this is committed."""
        before = self._lidarr.connection(conn)
        if before and before.address != connection.address:
            conn.execute("DELETE FROM lidarr_artists")  # The IDs belong to the other Lidarr.
        self._lidarr.save(conn, connection)
        self.ask_again(conn)

    def turn(self, conn: sqlite3.Connection, *, on: bool) -> None:
        """Call `go_on` once this is committed."""
        self._lidarr.turn(conn, on=on)
        self.ask_again(conn)

    # What Lidarr knows

    def ask_again(self, conn: sqlite3.Connection, mbid: str | None = None) -> None:
        """Has Lidarr asked about an artist again, or about all of them. What it said before
        counts until then. Call `go_on` once this is committed."""
        conn.execute(
            "UPDATE lidarr_artists SET asking = lower(hex(randomblob(8)))"
            " WHERE mbid = ifnull(?, mbid)",
            [mbid],
        )

    def go_on(self) -> None:
        """Tries again at once what failed before."""
        with self._lock:
            self._trouble = self._search_trouble = None
            self._failed.clear()
            self._search_failures = self._turned_away = 0
            self._unanswered.clear()
        self._wake.set()

    def do_next(self) -> datetime | None:
        """Asks Lidarr about one artist, or MusicBrainz about one song. If there is none now,
        returns when to look again.

        Only the thread of the checks does this (see checks.py).
        """
        now = self._clock.now()
        later = now + timedelta(days=1)
        with self._lock:
            trouble, failed = self._trouble, dict(self._failed)
        with self._database.read() as conn:
            connection = self._lidarr.in_use(conn)
            facts = _Facts.of(conn, now) if connection else None
            due = _due(conn, facts) if facts else []
        if not connection or not facts:
            return later
        if trouble and not trouble.is_over(now):
            return trouble.until
        # Those that were tried go last, so that they never keep the others waiting.
        due.sort(key=lambda artist: (artist.mbid in self._tried, self._tried.get(artist.mbid)))
        for artist in due:
            earlier = failed.get(artist.mbid)
            if not earlier or earlier.is_over(now):
                self._tried[artist.mbid] = now
                self._ask_about(connection, artist)
                return None
        search_at = self._search_next(connection, facts)
        return search_at and min([search_at, *(failed[artist.mbid].until for artist in due)])

    def _ask_about(self, connection: Connection, artist: _Due) -> None:
        asking = secrets.token_hex(8)
        with self._database.write() as conn:
            conn.execute(
                "INSERT INTO lidarr_artists (mbid, asking) VALUES (?, ?)"
                " ON CONFLICT DO UPDATE SET asking = excluded.asking",
                [artist.mbid, asking],
            )

        def counts(conn: sqlite3.Connection) -> bool:
            """Not if something changed meanwhile, such as the connection."""
            return bool(
                conn.execute(
                    "SELECT 1 FROM lidarr_artists WHERE mbid = ? AND asking = ?",
                    [artist.mbid, asking],
                ).fetchone()
            )

        trouble = None
        try:
            found = self._lidarr.artist(connection, artist.mbid)
            tracks = albums = []
            if found:
                with self._database.read() as conn:
                    if not counts(conn):
                        return
                tracks = self._lidarr.tracks(connection, found)
            if tracks:
                with self._database.read() as conn:
                    if not counts(conn):
                        return
                albums = self._lidarr.albums(connection, found)
            chosen = _choose(artist.songs, tracks, albums)
            others = {}
            with self._database.read() as conn:
                elsewhere = _from_musicbrainz(conn, artist, chosen.keys())
            for song, row in elsewhere.items():
                there = None
                if found:
                    with self._database.read() as conn:
                        if not counts(conn):
                            return
                    there = self._lidarr.album_by_mbid(connection, row["album_mbid"])
                others[song] = row, there
            with self._database.write() as conn:
                if not counts(conn):
                    return
                _save(conn, artist, found, chosen, others)
        except Exception as error:
            if isinstance(error, LidarrError):
                log.warning("Could not ask Lidarr about %s: %s", artist.name, error)
                message = str(error)
            else:
                log.exception("Could not ask Lidarr about %s", artist.name)
                message = "Something went wrong while asking Lidarr."
            trouble = _Trouble(message, self._clock.now())
            stops_all = isinstance(error, NotUsable)
        with self._lock:
            if trouble:
                with self._database.read() as conn:
                    if not counts(conn):
                        return
            self._trouble = trouble if trouble and stops_all else None
            self._failed.pop(artist.mbid, None)
            if trouble and not stops_all:
                self._failed[artist.mbid] = trouble

    def _search_next(self, connection: Connection, facts: _Facts) -> datetime | None:
        """Goes on asking MusicBrainz about one song. If nothing can be asked now, returns when to
        look again."""
        now = self._clock.now()
        with self._lock:
            trouble, unanswered = self._search_trouble, dict(self._unanswered)
        wanted, again_at = [], [facts.known.until]
        for artist, song in _to_search(facts):
            failure = unanswered.get((artist.mbid, song))
            if failure and not failure.is_over(now):
                again_at.append(failure.until)
            else:
                wanted.append((artist, song))
        if not wanted:
            return min(again_at)
        if trouble and not trouble.is_over(now):
            return trouble.until
        # As with the artists: those that were tried go last.
        wanted.sort(key=lambda one: ((at := self._searched.get(one)) is not None, at))
        artist, song = wanted[0]
        tried_before = self._searched.get((artist, song))
        self._searched[artist, song] = now

        def still_wanted() -> bool:
            with self._database.read() as conn:
                return self._lidarr.in_use(conn) == connection

        def stays_next() -> None:
            """As part of the answer may be there."""
            if tried_before:
                self._searched[artist, song] = tried_before
            else:
                del self._searched[artist, song]

        failure, only_this = None, False
        try:
            tracks = self._musicbrainz.tracks(artist.mbid, song, still_wanted)
            found = _choose_from_musicbrainz(song, tracks)
            there, is_known = None, True
            if found and still_wanted():
                try:
                    there = self._lidarr.album_by_mbid(connection, found.mbid)
                except LidarrError as error:
                    log.warning("Could not ask Lidarr about %s: %s", found.title, error)
                    is_known = False
            with self._database.write() as conn:
                if self._lidarr.in_use(conn) != connection:
                    return None
                _save_search(conn, now, artist, song, found, there)
                if not is_known:
                    self.ask_again(conn, artist.mbid)
        except NotWanted:
            return None
        except NotYet as error:
            stays_next()
            return error.until
        except Busy as error:
            with self._lock:
                self._turned_away = 1 if error.got_further else self._turned_away + 1
                usual = self._turned_away < BUSY_IS_USUAL
                if usual:  # Not for ever.
                    stays_next()
                self._search_trouble = _Trouble(
                    str(error),
                    self._clock.now(),
                    error.wait if usual else max(error.wait, BUSY_FOR_LONG),
                    is_usual=usual,
                )
            return None
        except MusicBrainzError as error:
            log.warning("Could not look for %s by %s: %s", song, artist.name, error)
            failure, only_this = str(error), isinstance(error, NoAnswerForSong)
        except Exception:
            log.exception("Could not look for %s by %s", song, artist.name)
            failure, only_this = "Something went wrong while asking MusicBrainz.", True
        with self._lock:
            if failure and not still_wanted():
                return None
            self._search_trouble = None
            self._turned_away = 0
            self._unanswered.pop((artist.mbid, song), None)
            if not failure or only_this:
                self._search_failures = 0
            if failure and only_this:
                self._unanswered[artist.mbid, song] = _Trouble(failure, self._clock.now())
            elif failure:
                longer = MUSICBRAINZ_AGAIN_AFTER * 2 ** min(self._search_failures, 10)
                self._search_failures += 1
                self._search_trouble = _Trouble(
                    failure, self._clock.now(), min(longer, TRY_AGAIN_AFTER)
                )
        return None

    # What the pages show

    def show(self, conn: sqlite3.Connection, songs: list[MissingSong]) -> Shown:
        connected = self._lidarr.connection(conn) is not None
        connection = self._lidarr.in_use(conn)
        if not connection:
            return Shown(connected, asks=False)
        now = self._clock.now()
        facts = _Facts.of(conn, now)
        due = _due(conn, facts)
        to_search = _to_search(facts)
        with self._lock:
            trouble = self._trouble
            search_trouble = self._search_trouble if to_search else None
            unanswered = {
                key: failure.message
                for key, failure in self._unanswered.items()
                if not failure.is_over(now)
            }
            failed = {
                mbid: failure for mbid, failure in self._failed.items() if not failure.is_over(now)
            }
        stuck = [artist for artist in due if artist.mbid in failed]
        if not due or (trouble and trouble.is_over(now)):
            trouble = None
        message = trouble.message if trouble else None
        if stuck and not message:
            message = f"{failed[stuck[0].mbid].message} This was about {stuck[0].name}."
        if search_trouble and (search_trouble.is_usual or search_trouble.is_over(now)):
            search_trouble = None
        searches = not search_trouble and any(
            (artist.mbid, song) not in unanswered for artist, song in to_search
        )
        offers = _offers(conn, connection, songs, facts)
        without = [song for song in songs if song.id not in offers]
        reasons, not_answered = _reasons(without, facts, unanswered)
        return Shown(
            connected,
            asks=True,
            waiting=not trouble and (len(stuck) < len(due) or searches),
            trouble=message,
            search_trouble=search_trouble.message if search_trouble else None,
            offers=offers,
            reasons=reasons,
            unanswered=frozenset(not_answered),
        )

    def requests(self, conn: sqlite3.Connection) -> list[AlbumRequest]:
        """The newest first."""
        return [
            AlbumRequest(
                id=row["id"],
                asked_at=datetime.fromisoformat(row["asked_at"]),
                artist_mbid=row["artist_mbid"],
                artist=row["artist_name"],
                song=row["song"],
                album=row["album_title"],
                state=row["state"],
                problem=row["problem"],
            )
            for row in conn.execute("SELECT * FROM album_requests ORDER BY id DESC")
        ]

    # Asking for an album

    def request(
        self,
        wanted: list[tuple[MissingSong, Offer]],
        confirm: Callable[[sqlite3.Connection], None],
        everything: Collection[str] = (),
    ) -> None:
        """Sets Lidarr to get these albums. The search follows (see album_searches.py). An album
        that Lidarr doesn't have is added first, with its artist if need be. The user must have
        confirmed exactly these albums, each only once here. `confirm` raises if they may not do
        this any more. `everything` has the MusicBrainz IDs of new artists by whom Lidarr should get
        all albums.

        A single album is asked for at once, and this raises NotSent if nothing was asked of
        Lidarr. Several take a while, so that happens in the background, and what goes wrong is
        kept with each request. Leaves out an album that is being asked for at this moment.
        """
        with self._database.write() as conn:
            confirm(conn)
            connection = self._lidarr.in_use(conn)
            if not connection:
                raise NotSent("Lidarr is turned off, so nothing was sent.")
            # Taken before Lidarr is asked, so that a second click can't get the same answer.
            taken = [
                _Request(number, offer, self._before(conn, connection, number, offer))
                for song, offer in wanted
                if (number := self._take(conn, connection, song, offer))
            ]
        if len(wanted) == 1:
            for one in taken:
                try:
                    self._carry_out(
                        connection, one, [], confirm, one.offer.artist_mbid in everything
                    )
                except BaseException:
                    self._forget(one.number)
                    raise
        elif taken:
            threading.Thread(
                target=self._carry_out_all,
                args=[connection, taken, confirm, set(everything)],
                name="albums",
                daemon=True,
            ).start()

    def _take(
        self, conn: sqlite3.Connection, connection: Connection, song: MissingSong, offer: Offer
    ) -> int | None:
        """Notes the request. None if the same album is being asked for at this moment."""
        taken = conn.execute(
            "INSERT INTO album_requests (asked_at, artist_mbid, artist_name, song,"
            " album_mbid, album_title, address, state)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, 'sending')"
            " ON CONFLICT DO NOTHING",
            [
                self._clock.now().isoformat(),
                song.artist_mbid,
                song.artist,
                song.title,
                offer.album_mbid,
                offer.title,
                connection.address,
            ],
        )
        return taken.lastrowid if taken.rowcount else None

    @staticmethod
    def _before(
        conn: sqlite3.Connection, connection: Connection, number: int, offer: Offer
    ) -> str | None:
        """The state of the last request for the same album."""
        row = conn.execute(
            "SELECT state FROM album_requests WHERE album_mbid = ? AND address = ?"
            " AND id < ? ORDER BY id DESC LIMIT 1",
            [offer.album_mbid, connection.address, number],
        ).fetchone()
        return row["state"] if row else None

    def _carry_out_all(
        self,
        connection: Connection,
        taken: list[_Request],
        confirm: Callable[[sqlite3.Connection], None],
        everything: set[str],  # Loses those that Lidarr was told of.
    ) -> None:
        along: set[str] = set()  # The albums that Lidarr was told of along with a new artist.
        with_everything: set[str] = set()  # The new artists by whom it gets all albums.
        for at, one in enumerate(taken):
            # Not those that went wrong, as the user is told that nothing was sent for them.
            others = [
                other.offer.album_mbid
                for other in taken[at + 1 :]
                if other.offer.artist_mbid == one.offer.artist_mbid
            ]
            try:
                artist = one.offer.artist_mbid
                if self._carry_out(connection, one, others, confirm, artist in everything):
                    along.update(others)
                    if artist in everything:
                        with_everything.add(artist)
                    everything.discard(artist)
                continue
            except AlreadySet:  # The user got what they want.
                if one.offer.album_mbid not in along:
                    self._forget(one.number)
                    continue
                # Lidarr added it by itself, along with the artist, but may not search for it.
                with self._database.write() as conn:
                    by_lidarr = one.offer.artist_mbid in with_everything
                    self._accept(conn, one.number, one.offer, None, by_lidarr=by_lidarr)
                self._wake.set()
                continue
            except Refused:
                problem, reason = "You were signed out, so nothing was sent.", ""
            except NotSent as error:
                problem, reason = str(error), str(error.__cause__ or "")
            except Exception:
                log.exception("The request for %s failed", one.offer.title)
                problem = reason = "Something went wrong."
            if one.offer.album_mbid in along:
                problem = f"Lidarr was told of it along with its artist, but not more. {reason}"
            with self._database.write() as conn:
                conn.execute(
                    "UPDATE album_requests SET state = 'unfinished', problem = ? WHERE id = ?",
                    [redact(problem.strip()), one.number],
                )
            self._wake.set()

    def _carry_out(
        self,
        connection: Connection,
        one: _Request,
        others: list[str],
        confirm: Callable[[sqlite3.Connection], None],
        everything: bool,
    ) -> bool:
        """Raises NotSent if nothing was asked of Lidarr. What goes wrong later is kept with the
        request. `others` are further albums by this artist that are still to be asked for. Says
        whether Lidarr was told of them too, which happens along with a new artist."""

        def check(conn: sqlite3.Connection) -> None:
            confirm(conn)
            if self._lidarr.in_use(conn) != connection:
                raise NotSent("The Lidarr settings were changed just now, so nothing was sent.")

        offer = one.offer
        with self._database.read() as conn:
            check(conn)  # With several albums, some time has passed.
        album, new = self._look_at(connection, offer, others, everything)
        with self._database.write() as conn:
            check(conn)
            if not album and not new:
                self.ask_again(conn, offer.artist_mbid)
            elif album and album.monitored:
                _is_set(conn, album.mbid)
        if not album and not new:
            raise NotSent(f"Lidarr doesn't have {offer.title} any more, so nothing was sent.")
        if album and album.monitored and one.before != "unfinished":
            if one.before not in ("accepted", "searching"):
                raise AlreadySet(
                    f"Lidarr is already set to get {offer.title}, so nothing was sent."
                )
            self._forget(one.number)  # The same request came twice.
            return False
        is_set = self._send(connection, one.number, offer, album, new)
        if not new or new["artist"].get("id"):
            return False
        return is_set or self._has_artist(connection, offer)

    def _look_at(
        self, connection: Connection, offer: Offer, others: list[str], everything: bool
    ) -> tuple[Album | None, dict[str, Any] | None]:
        """The album as it is in Lidarr now, or else what to send to add it. Neither if it was
        there, but is gone."""
        try:
            if offer.album_id is not None:
                album = self._lidarr.album(connection, offer.album_id)
                if not album or album.mbid != offer.album_mbid:
                    return None, None
            else:
                album = self._lidarr.album_by_mbid(connection, offer.album_mbid)
            if album and everything:
                self._too_late_for_everything(offer)
            if not album or not album.monitored:
                self._lidarr.check_settled(connection, offer.artist_mbid, offer.album_mbid)
            if album:
                return album, None
            new = self._lidarr.prepare(
                connection, offer.album_mbid, offer.artist_mbid, others, everything=everything
            )
            if new["artist"].get("id") and everything:
                self._too_late_for_everything(offer)
            if new["artist"].get("id") or offer.artist_monitored is None:
                return None, new
            # The user was asked about an album only, not about its artist.
            with self._database.write() as conn:
                self.ask_again(conn, offer.artist_mbid)
            raise NotSent(f"Lidarr doesn't have {offer.artist} any more, so nothing was sent.")
        except AlbumUnknown as error:
            with self._database.write() as conn:
                _does_not_count(conn, offer, self._clock.now())
            raise NotSent(f"{error} Nothing was sent.") from error
        except LidarrError as error:
            raise NotSent(f"{error} Nothing was sent.") from error

    def _too_late_for_everything(self, offer: Offer) -> NoReturn:
        """That is possible only while adding the artist."""
        with self._database.write() as conn:
            self.ask_again(conn, offer.artist_mbid)
        raise NotSent(
            f"Lidarr has {offer.artist} by now, so Tourtape can't have it get everything by them."
            " Nothing was sent."
        )

    def _forget(self, number: int) -> None:
        """Nothing was sent, so it was no request."""
        with self._database.write() as conn:
            conn.execute("DELETE FROM album_requests WHERE id = ?", [number])
        self._wake.set()

    def _has_artist(self, connection: Connection, offer: Offer) -> bool:
        """Whether a new artist got there, although Lidarr didn't confirm the album."""
        try:
            return self._lidarr.artist(connection, offer.artist_mbid) is not None
        except LidarrError:
            return False  # If they did, the next album finds out.

    def _got(self, connection: Connection, offer: Offer) -> bool:
        """Whether Lidarr has the album after all. Right after it added an artist, it can add their
        other albums itself, just before it is asked to."""
        try:
            album = self._lidarr.album_by_mbid(connection, offer.album_mbid)
        except LidarrError:
            return False
        return album is not None and album.monitored

    def _accept(
        self,
        conn: sqlite3.Connection,
        number: int,
        offer: Offer,
        before: Album | None,  # If Lidarr had it.
        *,
        by_lidarr: bool,
    ) -> None:
        """Lidarr is set to get the album. What follows is up to album_searches.py."""
        conn.execute(
            "UPDATE album_requests SET state = 'accepted', since = ?, by_lidarr = ?,"
            " searched_before = ?, files_before = ?, album_artist_mbid = ? WHERE id = ?",
            [
                self._clock.now().isoformat(),
                by_lidarr,
                before and before.searched,
                before.files if before else 0,
                offer.artist_mbid,
                number,
            ],
        )

    def _send(
        self,
        connection: Connection,
        number: int,
        offer: Offer,
        album: Album | None,
        new: dict[str, Any] | None,
    ) -> bool:
        """Says whether Lidarr is set to get the album now, as far as it told."""
        is_set, problem = album is not None and album.monitored, None
        try:
            if album:
                if not is_set:
                    self._lidarr.monitor(connection, album.id)
                    is_set = True
            else:
                self._lidarr.add(connection, new)
                is_set = True
        except Exception as error:
            if new and self._got(connection, offer):
                is_set = True
            elif isinstance(error, LidarrError):
                log.warning("Lidarr didn't accept the request for %s: %s", offer.title, error)
                reason = str(error)
            else:
                log.exception("The request for %s failed", offer.title)
                reason = "Something went wrong."
            if not (new and is_set):
                problem = f"Lidarr didn't confirm the request. {reason}"
        else:
            log.info("Lidarr accepted %s by %s", offer.title, offer.artist)
        by_lidarr = False
        if new:  # Also if it is still adding this artist with everything by them.
            options = new["artist"].get("addOptions") or {}
            by_lidarr = bool(options.get("searchForMissingAlbums"))
        with self._database.write() as conn:
            if problem:
                conn.execute(
                    "UPDATE album_requests SET state = 'unfinished', problem = ? WHERE id = ?",
                    [redact(problem), number],
                )
            else:
                self._accept(conn, number, offer, album, by_lidarr=by_lidarr)
            conn.execute(
                "DELETE FROM album_requests WHERE state NOT IN ('sending', 'accepted')"
                " AND asked_at < ? AND id NOT IN"
                " (SELECT id FROM album_requests ORDER BY id DESC LIMIT ?)",
                [(self._clock.now() - timedelta(days=1)).isoformat(), KEPT],
            )
            if is_set:
                _is_set(conn, offer.album_mbid)
            # Also because it may have done it, even if its answer didn't arrive.
            self.ask_again(conn, offer.artist_mbid)
        self._wake.set()
        return is_set


@dataclass(frozen=True)
class _Facts:
    """All that decides what to ask and to offer."""

    songs: list[MissingSong]
    holders: dict[str, list[_Holder]]  # Whose albums count for each song, by its ID, in order.
    doubts: dict[str, str]  # Why the original artist isn't among them, in words, by the same ID.
    known: _Known

    @classmethod
    def of(cls, conn: sqlite3.Connection, now: datetime) -> _Facts:
        songs = missing.songs(conn)
        uses_originals = playlist_choices.chosen(conn)["covers"] == "original"
        names: originals.Names | None = None
        by_name: dict[str, str | None] = {}
        holders, doubts = {}, {}
        for song in songs:
            holders[song.id] = [_Holder(song.artist_mbid, song.artist)]
            name = song.original_artist or ""
            if not song.is_cover:
                doubts[song.id] = "If it's a cover, setlist.fm doesn't say whose."
                continue
            if not uses_originals:
                doubts[song.id] = (
                    "You count covers as missing, so the original artist wasn't looked at."
                )
                continue
            if originals.is_nobody(name):
                continue
            mbid = song.original_artist_mbid
            if not mbid:
                if name not in by_name:
                    names = names or originals.Names(conn)
                    by_name[name] = originals.look_up(conn, name, names).artist
                mbid = by_name[name]
            # Without a MusicBrainz ID, neither service can be asked.
            if not mbid:
                doubts[song.id] = f"setlist.fm doesn't say exactly who {name} is."
            elif mbid.startswith(originals.WITHOUT_ID):
                doubts[song.id] = f"Your library has no MusicBrainz ID for {name}."
            elif mbid != song.artist_mbid:
                holders[song.id].append(_Holder(mbid, name or "the original artist"))
        return cls(songs, holders, doubts, _known(conn, now))


def _known(conn: sqlite3.Connection, now: datetime) -> _Known:
    looked_up, until = set(), now + timedelta(days=1)
    for row in conn.execute("SELECT * FROM musicbrainz_albums"):
        ends = datetime.fromisoformat(row["asked_at"]) + LOOK_AGAIN_AFTER
        if not row["album_mbid"]:
            if not now < ends <= now + LOOK_AGAIN_AFTER:  # Or the clock was set back.
                continue
            until = min(until, ends)
        looked_up.add((row["artist_mbid"], row["song"]))
    return _Known(
        albums={
            (row["artist_mbid"], row["song"]): row
            for row in conn.execute(
                "SELECT album.*, artist.monitored AS artist_monitored FROM lidarr_albums album"
                " JOIN lidarr_artists artist ON artist.mbid = album.artist_mbid"
            )
        },
        answered={
            row["mbid"]: frozenset(json.loads(row["songs"]))
            for row in conn.execute("SELECT mbid, songs FROM lidarr_artists WHERE songs NOTNULL")
        },
        looked_up=frozenset(looked_up),
        until=until,
    )


def _due(conn: sqlite3.Connection, facts: _Facts) -> list[_Due]:
    """The artists that Lidarr has to be asked about."""
    holders, known = facts.holders, facts.known
    names: dict[str, str] = {}
    wanted: dict[str, set[str]] = {}
    for song in facts.songs:
        for holder in holders[song.id]:
            names.setdefault(holder.mbid, holder.name)
            wanted.setdefault(holder.mbid, set()).add(song.title)
            if not known.lacks(holder, song.title):
                break  # The original artist isn't needed, or not yet.
    answered = {
        row["mbid"]: set(json.loads(row["songs"]))
        for row in conn.execute(
            "SELECT mbid, songs FROM lidarr_artists WHERE asking IS NULL AND songs NOTNULL"
        )
    }
    artists = [_Due(mbid, names[mbid], tuple(sorted(titles))) for mbid, titles in wanted.items()]
    # The answer also covers fewer songs, such as after the user ignored one.
    return [
        artist
        for artist in artists
        if artist.mbid not in answered or not answered[artist.mbid].issuperset(artist.songs)
    ]


def _to_search(facts: _Facts) -> list[tuple[_Holder, str]]:
    """What MusicBrainz has to be asked, once Lidarr has answered: the artist and the song."""
    holders, known = facts.holders, facts.known
    wanted: dict[tuple[_Holder, str], None] = {}
    for song in facts.songs:
        for holder in holders[song.id]:
            if not known.lacks(holder, song.title):
                break
            if (holder.mbid, song.title) not in known.looked_up:
                wanted[holder, song.title] = None
                break
    return list(wanted)


def _choose(
    songs: tuple[str, ...], tracks: list[Track], albums: list[Album]
) -> dict[str, tuple[Album, Track]]:
    """The album to offer for each song: the earliest studio album if there is one, however it
    spells the title. Nothing if it isn't clear."""
    by_id = {album.id: album for album in albums}
    of = {str(track.id): track for track in tracks if track.album_id in by_id}
    candidates = [
        media_server.Track(
            id=number,
            title=track.title,
            album_id=str(track.album_id),
            album=by_id[track.album_id].title,
            album_kind=by_id[track.album_id].kind,
            released=by_id[track.album_id].released,
        )
        for number, track in of.items()
    ]
    chosen = {}
    for song, found in matching.earliest(songs, candidates).items():
        if found:
            track = of[found.id]
            chosen[song] = by_id[track.album_id], track
    return chosen


def _choose_from_musicbrainz(
    song: str, tracks: list[musicbrainz.Track]
) -> musicbrainz.Album | None:
    """By the same rules."""
    candidates = [
        media_server.Track(
            id=str(number),
            title=track.title,
            album_id=track.album.mbid,
            album=track.album.title,
            album_kind=track.kind,
            released=track.album.released,
        )
        for number, track in enumerate(tracks)
    ]
    found = matching.earliest([song], candidates)[song]
    return tracks[int(found.id)].album if found else None


def _from_musicbrainz(
    conn: sqlite3.Connection, artist: _Due, chosen: Collection[str]
) -> dict[str, sqlite3.Row]:
    """The albums that it knew for the songs that nothing was chosen for."""
    rows = conn.execute(
        "SELECT * FROM musicbrainz_albums WHERE artist_mbid = ? AND album_mbid NOTNULL",
        [artist.mbid],
    )
    return {
        row["song"]: row
        for row in rows
        if row["song"] in artist.songs and row["song"] not in chosen
    }


def _save(
    conn: sqlite3.Connection,
    artist: _Due,
    found: Artist | None,
    chosen: dict[str, tuple[Album, Track]],
    others: dict[str, tuple[sqlite3.Row, Album | None]],
) -> None:
    """`others` are albums that MusicBrainz knew, and how Lidarr has them if it does."""
    conn.execute(
        "UPDATE lidarr_artists SET asking = NULL, songs = ?, monitored = ? WHERE mbid = ?",
        [json.dumps(artist.songs), found and found.monitored, artist.mbid],
    )
    conn.execute("DELETE FROM lidarr_albums WHERE artist_mbid = ?", [artist.mbid])
    for song, (album, track) in chosen.items():
        _save_album(conn, artist.mbid, song, album, has_song=track.in_lidarr)
    for song, (row, there) in others.items():
        _save_album(conn, artist.mbid, song, there or row)


def _save_search(
    conn: sqlite3.Connection,
    now: datetime,
    artist: _Holder,
    song: str,
    found: musicbrainz.Album | None,
    there: Album | None,
) -> None:
    conn.execute(
        "REPLACE INTO musicbrainz_albums VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            *(artist.mbid, song, now.isoformat()),
            *((found.mbid, found.title, found.types, found.released) if found else [None] * 4),
        ],
    )
    row = conn.execute(
        "SELECT * FROM musicbrainz_albums WHERE artist_mbid = ? AND song = ?", [artist.mbid, song]
    ).fetchone()
    if found and _known(conn, now).lacks(artist, song):
        _save_album(conn, artist.mbid, song, there or row)


def _save_album(
    conn: sqlite3.Connection,
    artist_mbid: str,
    song: str,
    album: Album | sqlite3.Row,
    *,
    has_song: bool = False,
) -> None:
    """`album` is one in Lidarr, or a row about one that only MusicBrainz has."""
    values: tuple
    if isinstance(album, Album):
        values = (album.id, album.mbid, album.title, album.types, album.released, album.monitored)
    else:
        about = ("album_mbid", "title", "types", "released")
        values = (None, *(album[name] for name in about), False)
    conn.execute(
        "INSERT INTO lidarr_albums VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [artist_mbid, song, *values, has_song],
    )


def _does_not_count(conn: sqlite3.Connection, offer: Offer, now: datetime) -> None:
    """Lidarr can't add this album, so the next best one gets a chance, for a while."""
    conn.execute(
        "UPDATE musicbrainz_albums SET asked_at = ?, album_mbid = NULL, title = NULL,"
        " types = NULL, released = NULL WHERE album_mbid = ?",
        [now.isoformat(), offer.album_mbid],
    )
    conn.execute(
        "DELETE FROM lidarr_albums WHERE album_id IS NULL AND album_mbid = ?", [offer.album_mbid]
    )


def _is_set(conn: sqlite3.Connection, album_mbid: str) -> None:
    conn.execute("UPDATE lidarr_albums SET monitored = 1 WHERE album_mbid = ?", [album_mbid])


def _offers(
    conn: sqlite3.Connection, connection: Connection, songs: list[MissingSong], facts: _Facts
) -> dict[str, Offer]:
    newest = {  # The last request to this Lidarr for each album.
        row["album_mbid"]: row
        for row in conn.execute(
            "SELECT * FROM album_requests WHERE address = ? ORDER BY id", [connection.address]
        )
    }
    holders, known = facts.holders, facts.known.albums
    offers = {}
    for song in songs:
        holder = next((h for h in holders[song.id] if (h.mbid, song.title) in known), None)
        if not holder:
            continue
        row = known[holder.mbid, song.title]
        request = newest.get(row["album_mbid"])
        state = _state(row, request["state"] if request else None)
        offers[song.id] = Offer(
            album_id=row["album_id"],
            album_mbid=row["album_mbid"],
            title=row["title"],
            types=row["types"],
            released=row["released"],
            artist_mbid=holder.mbid,
            artist=holder.name,
            artist_monitored=_flag(row["artist_monitored"]),
            state=state,
            problem=request["problem"] if request and state != State.HAS_SONG else None,
        )
    return offers


def _flag(value: int | None) -> bool | None:
    return None if value is None else bool(value)


def _reasons(
    songs: list[MissingSong], facts: _Facts, unanswered: dict[tuple[str, str], str]
) -> tuple[dict[str, str], set[str]]:
    """Why there is no album for these songs. Nothing for one that is still being looked for. Also
    the songs for which that is only because MusicBrainz didn't answer."""
    reasons, failed = {}, set()
    for song in songs:
        for holder in facts.holders[song.id]:
            key = holder.mbid, song.title
            if not facts.known.lacks(holder, song.title):
                break
            if key not in facts.known.looked_up:
                if key in unanswered:
                    reasons[song.id] = f"{unanswered[key]} It is asked again later."
                    failed.add(song.id)
                break
        else:
            names = " or ".join(holder.name for holder in facts.holders[song.id])
            reason = f"No album by {names} with this song was found."
            reasons[song.id] = f"{reason} {facts.doubts.get(song.id, '')}".strip()
    return reasons, failed


def _state(album: sqlite3.Row, request: str | None) -> State:
    if request == "sending":
        return State.SENDING
    if album["has_song"]:
        return State.HAS_SONG
    if not album["monitored"]:
        return State.OFFERED
    if request in ("accepted", "searching"):
        return State.SEARCHING
    return State.UNSEARCHED if request == "unfinished" else State.SET
