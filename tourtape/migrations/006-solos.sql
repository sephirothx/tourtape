-- The solos and jams on each artist's latest tour, whether or not they count as songs.
CREATE TABLE solos (
    artist_mbid TEXT NOT NULL,
    title TEXT NOT NULL,
    in_library INTEGER NOT NULL, -- 1 if the last rebuild found a track with this exact title.
    PRIMARY KEY (artist_mbid, title)
) STRICT;

-- Medleys, solos and jams count differently from now on, so every tour is worked out again.
UPDATE tracked_artists SET read_at = NULL;
