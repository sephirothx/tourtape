-- The album that each song of a tour counts for in the statistics: the earliest one in the library
-- on which the artist on tour recorded it. Unlike a match, it doesn't depend on what the user
-- chose, and songs that aren't looked for have one too. Replaced as a whole at each rebuild. A
-- song that is on no such album has no row.
CREATE TABLE song_albums (
    tour_id INTEGER NOT NULL REFERENCES tours (id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    original_artist TEXT NOT NULL, -- '' if it isn't a cover.
    original_artist_mbid TEXT NOT NULL,
    album TEXT NOT NULL,
    released TEXT, -- NULL also if it comes from a match of before.
    PRIMARY KEY (tour_id, title, original_artist, original_artist_mbid)
) STRICT;
-- Until the next rebuild, and for artists who aren't tracked any more, the matches so far.
INSERT INTO song_albums
SELECT tour_id, title, original_artist, original_artist_mbid, album, NULL FROM matches
WHERE track_id IS NOT NULL AND album IS NOT NULL AND by_original_artist = 0 AND recorded_by IS NULL;
UPDATE tracked_artists SET rebuild_request = lower(hex(randomblob(8))) WHERE read_at IS NOT NULL;
