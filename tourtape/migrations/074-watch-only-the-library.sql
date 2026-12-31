-- Only the media server is asked whether an album has arrived, no longer Lidarr.
ALTER TABLE album_arrivals DROP COLUMN address;
ALTER TABLE album_arrivals DROP COLUMN files_before;
ALTER TABLE album_arrivals DROP COLUMN in_lidarr;
