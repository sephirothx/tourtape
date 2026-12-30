-- An album can now come from MusicBrainz, and not be in Lidarr yet.
CREATE TABLE lidarr_albums_new (
    artist_mbid TEXT NOT NULL REFERENCES lidarr_artists (mbid) ON DELETE CASCADE, -- Whose album it is.
    song TEXT NOT NULL,
    album_id INTEGER, -- In Lidarr. NULL if Lidarr doesn't have the album.
    album_mbid TEXT NOT NULL,
    title TEXT NOT NULL,
    types TEXT NOT NULL, -- What Lidarr or MusicBrainz calls it, such as "Album, Live".
    released TEXT,
    monitored INTEGER NOT NULL, -- Whether Lidarr is set to get it.
    has_song INTEGER NOT NULL, -- Whether Lidarr has a file of the song on this album.
    PRIMARY KEY (artist_mbid, song)
) STRICT;
INSERT INTO lidarr_albums_new SELECT * FROM lidarr_albums;
DROP TABLE lidarr_albums;
ALTER TABLE lidarr_albums_new RENAME TO lidarr_albums;

-- What MusicBrainz said about a missing song that Lidarr knows no album for.
CREATE TABLE musicbrainz_albums (
    artist_mbid TEXT NOT NULL,
    song TEXT NOT NULL,
    asked_at TEXT NOT NULL,
    album_mbid TEXT, -- NULL if it knows no album either. The rest is NULL too then.
    title TEXT,
    types TEXT,
    released TEXT,
    PRIMARY KEY (artist_mbid, song)
) STRICT;
