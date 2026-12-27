-- Single values, as JSON. A new setting needs no migration.
CREATE TABLE settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
) STRICT;

-- A copy of the artists in the media server, replaced as a whole each time they are read.
-- Don't refer to these rows: what belongs to an artist is stored under the MusicBrainz ID.
CREATE TABLE library_artists (
    media_id TEXT PRIMARY KEY,
    mbid TEXT, -- NULL if the media server has none. Two rows can share one.
    name TEXT NOT NULL,
    picture TEXT, -- Where the media server keeps the picture.
    position INTEGER NOT NULL
) STRICT;
