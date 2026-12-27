-- Original artists for whom setlist.fm gave only a name that is not enough to find them. This
-- belongs to the name, so it is the same on every tour.
CREATE TABLE original_artists (
    name TEXT PRIMARY KEY, -- In the form in which names are compared.
    -- Whom the user can choose from, as JSON. Empty if there is no need to choose.
    candidates TEXT NOT NULL,
    choice TEXT, -- The key of a library artist, or 'none'. NULL if the user never chose.
    declined TEXT NOT NULL DEFAULT '[]' -- With 'none': the keys of those it was about, as JSON.
) STRICT;

-- More titles count as a solo from now on, so every tour is worked out again. Those that may be
-- in the library stay until a rebuild has looked, so that they don't leave the playlist meanwhile.
INSERT OR IGNORE INTO solos (artist_mbid, title, in_library)
SELECT tours.artist_mbid, matches.title, 1 FROM matches JOIN tours ON tours.id = matches.tour_id
WHERE tours.latest = 1 AND track_id IS NOT NULL AND by_original_artist = 0 AND title LIKE '%solo%';
UPDATE tracked_artists SET read_at = NULL;
-- Covers are looked for by name too. This doesn't need the shows.
UPDATE tracked_artists SET rebuild_request = lower(hex(randomblob(8)))
WHERE mbid IN (SELECT artist_mbid FROM tours WHERE latest = 1);
