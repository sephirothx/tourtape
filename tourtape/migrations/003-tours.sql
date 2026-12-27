-- Everything here belongs to an artist's MusicBrainz ID, not to a row of library_artists.
CREATE TABLE tracked_artists (
    mbid TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    tracked_at TEXT NOT NULL,
    read_at TEXT -- When the latest tour was last read. NULL if it still has to be.
) STRICT;

-- What was worked out from a tour's shows. The setlists themselves are never kept.
CREATE TABLE tours (
    id INTEGER PRIMARY KEY,
    artist_mbid TEXT NOT NULL,
    label TEXT NOT NULL,
    latest INTEGER NOT NULL, -- 1 for the artist's latest tour. Earlier ones stay.
    shows INTEGER NOT NULL,
    first_day TEXT NOT NULL,
    last_day TEXT NOT NULL,
    credit_url TEXT NOT NULL,
    UNIQUE (artist_mbid, label)
) STRICT;

-- Replaced as a whole each time the tour is worked out.
CREATE TABLE tour_songs (
    tour_id INTEGER NOT NULL REFERENCES tours (id) ON DELETE CASCADE,
    number INTEGER NOT NULL, -- The typical set in concert order, then the other songs.
    title TEXT NOT NULL,
    original_artist TEXT, -- Of a cover.
    original_artist_mbid TEXT,
    shows INTEGER NOT NULL,
    position REAL NOT NULL,
    encore_share REAL NOT NULL,
    typical INTEGER NOT NULL,
    PRIMARY KEY (tour_id, number)
) STRICT;
