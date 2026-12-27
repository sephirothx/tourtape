-- The artists with missing songs that Lidarr was asked about.
CREATE TABLE lidarr_artists (
    mbid TEXT PRIMARY KEY,
    asking TEXT, -- A new random value each time Lidarr has to be asked. NULL once it answered.
    songs TEXT, -- The missing songs that the answer is about, as JSON.
    monitored INTEGER -- Whether Lidarr looks for this artist's albums. NULL if it doesn't have them.
) STRICT;

-- The album that holds a missing song, if Lidarr knows one. Only for songs of the artist's own.
CREATE TABLE lidarr_albums (
    artist_mbid TEXT NOT NULL REFERENCES lidarr_artists (mbid) ON DELETE CASCADE,
    song TEXT NOT NULL,
    album_id INTEGER NOT NULL, -- In Lidarr.
    album_mbid TEXT NOT NULL,
    title TEXT NOT NULL,
    types TEXT NOT NULL, -- What Lidarr calls it, such as "Album, Live".
    released TEXT,
    monitored INTEGER NOT NULL, -- Whether Lidarr is set to get it.
    has_song INTEGER NOT NULL, -- Whether Lidarr has a file of the song on this album.
    PRIMARY KEY (artist_mbid, song)
) STRICT;

-- Asking Lidarr to add an album, after the user confirmed it. The newest are kept.
CREATE TABLE album_requests (
    id INTEGER PRIMARY KEY,
    asked_at TEXT NOT NULL,
    artist_mbid TEXT NOT NULL,
    artist_name TEXT NOT NULL,
    song TEXT NOT NULL,
    album_mbid TEXT NOT NULL,
    album_title TEXT NOT NULL,
    address TEXT NOT NULL, -- Of the Lidarr that was asked.
    state TEXT NOT NULL, -- sending, searching (Lidarr accepted it) or unfinished
    problem TEXT -- Why it is unfinished, in words for the user.
) STRICT;

-- However often the button is pressed, an album is asked for once at a time.
CREATE UNIQUE INDEX album_requests_sending ON album_requests (album_mbid) WHERE state = 'sending';
