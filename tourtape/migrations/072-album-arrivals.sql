-- The albums that Lidarr searched for at the user's request, for the days in which Tourtape looks
-- whether their songs have arrived.
CREATE TABLE album_arrivals (
    album_mbid TEXT PRIMARY KEY,
    album_title TEXT NOT NULL,
    address TEXT NOT NULL, -- Of Lidarr.
    album_artist_mbid TEXT NOT NULL,
    songs TEXT NOT NULL, -- The missing songs on it, as JSON: who plays it on tour, and its title.
    files_before INTEGER NOT NULL, -- How many of its tracks Lidarr had before.
    since TEXT NOT NULL, -- When it searched or, after that, when the files were there.
    in_lidarr INTEGER NOT NULL DEFAULT 0, -- Whether the files are there.
    seen TEXT -- Which tracks by the album's artist the media server had at the last look. Only changes count.
);

-- The number says more than whether there were any.
ALTER TABLE album_requests ADD COLUMN files_before INTEGER; -- How many of its tracks Lidarr had before the request. NULL if that isn't known.
UPDATE album_requests SET files_before = 0 WHERE had_files = 0;
ALTER TABLE album_requests DROP COLUMN had_files;
