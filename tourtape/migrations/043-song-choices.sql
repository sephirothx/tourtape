-- What the user decided about a song by the artist who plays it, on all of their tours.
CREATE TABLE song_choices (
    artist_mbid TEXT NOT NULL,
    artist_name TEXT NOT NULL,
    title TEXT NOT NULL,
    original_artist TEXT NOT NULL, -- '' if it isn't a cover.
    original_artist_mbid TEXT NOT NULL,
    ignored INTEGER NOT NULL, -- 1 for an ignored song. It has none of the following.
    track_id TEXT, -- In the media server. NULL if it was chosen in another library.
    track_guid TEXT, -- Tells it from another track that got the same ID later.
    track_title TEXT,
    track_artist TEXT,
    track_artist_key TEXT, -- As in Library.tracks. NULL if that means somebody else by now.
    track_album TEXT,
    known TEXT, -- The tracks that were no better match, as JSON. NULL until the next rebuild.
    better TEXT, -- The better match that waits for an answer, as JSON.
    PRIMARY KEY (artist_mbid, title, original_artist, original_artist_mbid)
) STRICT;

ALTER TABLE matches ADD COLUMN track_title TEXT; -- NULL also if an older version found it.
ALTER TABLE matches ADD COLUMN chosen INTEGER NOT NULL DEFAULT 0; -- 1 if the user chose it.
ALTER TABLE matches ADD COLUMN recorded_by TEXT; -- Of a chosen one, if not the artist on tour.
