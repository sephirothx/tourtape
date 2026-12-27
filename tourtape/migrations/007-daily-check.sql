-- Marks of the artist's newest shows, as JSON, to see whether something changed there. They are
-- hashes, not setlists. NULL if the whole tour has to be read to have any.
ALTER TABLE tracked_artists ADD COLUMN newest_shows TEXT;
-- When their shows were last asked for, whether or not it worked. The longest ago goes first.
ALTER TABLE tracked_artists ADD COLUMN tried_at TEXT;

-- 1 from before the playlist is changed until that is done.
ALTER TABLE tour_playlists ADD COLUMN unfinished INTEGER NOT NULL DEFAULT 1;
UPDATE tour_playlists SET unfinished = 0 WHERE named = 1;
-- When the media server was last asked to create it.
ALTER TABLE tour_playlists ADD COLUMN creating_since TEXT;

-- The newest checks. Older ones are deleted when a check starts.
CREATE TABLE checks (
    id INTEGER PRIMARY KEY,
    started_at TEXT NOT NULL,
    by_user INTEGER NOT NULL, -- 0 if it was the daily one.
    ended_at TEXT, -- NULL while it runs. A restart goes on with it.
    problem TEXT -- Why it ended early.
) STRICT;

CREATE TABLE check_results (
    check_id INTEGER NOT NULL REFERENCES checks (id) ON DELETE CASCADE,
    artist_mbid TEXT NOT NULL,
    artist_name TEXT NOT NULL,
    -- In words for the user. A change is added at once, also before the artist's turn has ended.
    changes TEXT NOT NULL DEFAULT '',
    problem TEXT NOT NULL DEFAULT '',
    checked INTEGER NOT NULL DEFAULT 0, -- 1 when the artist's turn has ended.
    PRIMARY KEY (check_id, artist_mbid)
) STRICT;
