-- The name stays known when the artist is not tracked any more and has left the library.
ALTER TABLE tours ADD COLUMN artist_name TEXT NOT NULL DEFAULT '';
UPDATE tours SET artist_name = coalesce(
    (SELECT name FROM tracked_artists WHERE mbid = artist_mbid),
    (SELECT name FROM library_artists WHERE mbid = artist_mbid),
    'Unknown artist'
);
