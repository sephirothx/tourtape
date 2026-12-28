-- Set to a new random value each time a rebuild of the latest tour's playlist is asked for.
-- NULL once that rebuild is done, so a restart loses nothing.
ALTER TABLE tracked_artists ADD COLUMN rebuild_request TEXT;
UPDATE tracked_artists SET rebuild_request = lower(hex(randomblob(8))) WHERE read_at IS NOT NULL;

-- The playlists that Tourtape made. It never changes any other. Another server, or another
-- account on it, gets its own playlist, and the earlier one is remembered.
CREATE TABLE tour_playlists (
    tour_id INTEGER NOT NULL REFERENCES tours (id) ON DELETE CASCADE,
    server_id TEXT NOT NULL,
    account_id TEXT NOT NULL,
    name TEXT NOT NULL, -- Fixed when the playlist is created.
    first_name TEXT NOT NULL, -- A unique one, by which it is found if its ID never arrived.
    playlist_id TEXT, -- NULL from just before it is created until its ID is known.
    playlist_guid TEXT, -- Tells it from another playlist that got the same ID later.
    named INTEGER NOT NULL DEFAULT 0, -- 1 once it has its real name.
    PRIMARY KEY (tour_id, server_id, account_id)
) STRICT;

-- The match of each song, replaced as a whole at each rebuild. This is not part of tour_songs,
-- whose rows are replaced when the shows are read. A song without a row wasn't looked for yet.
CREATE TABLE matches (
    tour_id INTEGER NOT NULL REFERENCES tours (id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    original_artist TEXT NOT NULL, -- '' if it isn't a cover.
    original_artist_mbid TEXT NOT NULL,
    track_id TEXT, -- In the media server. NULL for a missing song.
    PRIMARY KEY (tour_id, title, original_artist, original_artist_mbid)
) STRICT;
