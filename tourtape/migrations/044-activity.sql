-- What happened outside of the checks, for Activity: work of Tourtape, and what the user did with
-- artists and songs. The newest of each are kept.
CREATE TABLE activity (
    id INTEGER PRIMARY KEY,
    happened_at TEXT NOT NULL,
    by_user INTEGER NOT NULL, -- 0 for work of Tourtape.
    artist_mbid TEXT, -- NULL if it isn't about one artist. So is the name.
    artist_name TEXT,
    song TEXT, -- What tells the song apart (SongId), as JSON. NULL if it isn't about one song.
    message TEXT NOT NULL, -- In words for the user.
    failed INTEGER NOT NULL DEFAULT 0,
    times INTEGER NOT NULL DEFAULT 1, -- How often the same failure happened in a row.
    last_at TEXT NOT NULL, -- When it happened last.
    going_on TEXT UNIQUE -- What it is part of, as long as more can be added to it. Then NULL.
) STRICT;
