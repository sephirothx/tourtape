-- Whether Lidarr really searched. After "sending", a request is now "accepted" until Lidarr shows
-- that it asked the indexers. Only then it is "searching".
ALTER TABLE album_requests ADD COLUMN since TEXT; -- When it was accepted.
ALTER TABLE album_requests ADD COLUMN album_artist_mbid TEXT; -- Whose album it is, which for a cover isn't the artist on tour.
ALTER TABLE album_requests ADD COLUMN by_lidarr INTEGER NOT NULL DEFAULT 0; -- Whether Lidarr searches by itself, with all albums of a new artist.
ALTER TABLE album_requests ADD COLUMN searched_before TEXT; -- The last search that Lidarr knew of before the request.
ALTER TABLE album_requests ADD COLUMN had_files INTEGER NOT NULL DEFAULT 1; -- Whether Lidarr had files of it before the request. If not, new ones prove a search.
ALTER TABLE album_requests ADD COLUMN refreshed INTEGER NOT NULL DEFAULT 0; -- Whether Lidarr was told to read the album.
ALTER TABLE album_requests ADD COLUMN set_again INTEGER NOT NULL DEFAULT 0; -- Whether Lidarr was told a second time to get it.
ALTER TABLE album_requests ADD COLUMN searches INTEGER NOT NULL DEFAULT 0; -- How often it was told to search.
ALTER TABLE album_requests ADD COLUMN command_id INTEGER; -- The last search, in Lidarr.
ALTER TABLE album_requests ADD COLUMN command_at TEXT;

-- Until now a request counted as searched once it was accepted. Lidarr is asked whether that is
-- true. As it has had its two searches, none is started without the user.
UPDATE album_requests SET state = 'accepted', searches = 2
WHERE state = 'searching'
    AND address = (SELECT json_extract(value, '$.address') FROM settings WHERE key = 'lidarr')
    AND id IN (SELECT max(id) FROM album_requests GROUP BY album_mbid, address);
