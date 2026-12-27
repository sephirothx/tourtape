BEGIN TRANSACTION;
CREATE TABLE library_artists (
    media_id TEXT PRIMARY KEY,
    mbid TEXT, -- NULL if the media server has none. Two rows can share one.
    name TEXT NOT NULL,
    picture TEXT, -- Where the media server keeps the picture.
    position INTEGER NOT NULL
) STRICT;
INSERT INTO "library_artists" VALUES('19','00000019-1111-4111-8111-111111111111','Quiet Duo','/library/metadata/19/thumb/1790000000',0);
INSERT INTO "library_artists" VALUES('17','00000017-1111-4111-8111-111111111111','Sample Band','/library/metadata/17/thumb/1790000000',1);
CREATE TABLE matches (
    tour_id INTEGER NOT NULL REFERENCES tours (id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    original_artist TEXT NOT NULL, -- '' if it isn't a cover.
    original_artist_mbid TEXT NOT NULL,
    track_id TEXT, -- In the media server. NULL for a missing song.
    PRIMARY KEY (tour_id, title, original_artist, original_artist_mbid)
) STRICT;
INSERT INTO "matches" VALUES(1,'One','','','18');
INSERT INTO "matches" VALUES(1,'Two','','',NULL);
CREATE TABLE media_server_sign_ins (
    key_hash TEXT PRIMARY KEY,
    page TEXT NOT NULL, -- Where it was started, and the only place where it counts.
    place TEXT NOT NULL, -- The device's address. Each may have only a few.
    sign_in_id TEXT, -- NULL until the media server has answered. So is the next one.
    url TEXT,
    started_at TEXT NOT NULL
) STRICT;
CREATE TABLE migrations (name TEXT PRIMARY KEY) STRICT;
INSERT INTO "migrations" VALUES('002-settings-and-library');
INSERT INTO "migrations" VALUES('003-tours');
INSERT INTO "migrations" VALUES('004-tour-playlists');
INSERT INTO "migrations" VALUES('008-sign-in');
INSERT INTO "migrations" VALUES('011-tour-artist-name');
CREATE TABLE sessions (
    key_hash TEXT PRIMARY KEY,
    expires_at TEXT NOT NULL,
    -- The media server account that was last signed in to in this session, and when.
    account_id TEXT,
    account_seen_at TEXT
) STRICT;
CREATE TABLE settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
) STRICT;
INSERT INTO "settings" VALUES('installation_id','"4c99f99f-810a-4ad2-806a-775a8f3d16fd"');
INSERT INTO "settings" VALUES('media_server','{"connection": {"account": {"id": "1000001", "name": "Sample User", "token": "made-up-account-token"}, "server_id": "sample-machine-1", "server_name": "Sample Server", "address": "http://PLEX-ADDRESS", "address_typed": false, "token": "made-up-server-token"}, "library": {"id": "1", "name": "Music"}}');
INSERT INTO "settings" VALUES('library_read_at','"2026-07-01T12:00:00+00:00"');
INSERT INTO "settings" VALUES('setlistfm_key','"made-up-key"');
INSERT INTO "settings" VALUES('setlistfm_requests','{"day": "2026-07-01", "count": 3}');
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
INSERT INTO "tour_playlists" VALUES(1,'sample-machine-1','1000001','Sample Band – Sample Tour (2026)','Sample Band – Sample Tour (2026) [Tourtape f30db99d92ce8c31]','20','com.plexapp.agents.none://made-up-sample-machine-1-5002',1);
CREATE TABLE tour_songs (
    tour_id INTEGER NOT NULL REFERENCES tours (id) ON DELETE CASCADE,
    number INTEGER NOT NULL, -- The typical set in concert order, then the other songs.
    title TEXT NOT NULL,
    original_artist TEXT, -- Of a cover.
    original_artist_mbid TEXT,
    shows INTEGER NOT NULL,
    position REAL NOT NULL,
    encore_share REAL NOT NULL,
    typical INTEGER NOT NULL,
    PRIMARY KEY (tour_id, number)
) STRICT;
INSERT INTO "tour_songs" VALUES(1,0,'One',NULL,NULL,1,0.25,0.0,1);
INSERT INTO "tour_songs" VALUES(1,1,'Two',NULL,NULL,1,0.75,0.0,1);
CREATE TABLE tours (
    id INTEGER PRIMARY KEY,
    artist_mbid TEXT NOT NULL,
    label TEXT NOT NULL,
    latest INTEGER NOT NULL, -- 1 for the artist's latest tour. Earlier ones stay.
    shows INTEGER NOT NULL,
    first_day TEXT NOT NULL,
    last_day TEXT NOT NULL,
    credit_url TEXT NOT NULL, artist_name TEXT NOT NULL DEFAULT '',
    UNIQUE (artist_mbid, label)
) STRICT;
INSERT INTO "tours" VALUES(1,'00000017-1111-4111-8111-111111111111','Sample Tour',1,1,'2026-06-01','2026-06-01','https://www.setlist.fm/setlists/sample-band-00000017.html','Sample Band');
CREATE TABLE tracked_artists (
    mbid TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    tracked_at TEXT NOT NULL,
    read_at TEXT -- When the latest tour was last read. NULL if it still has to be.
, rebuild_request TEXT) STRICT;
INSERT INTO "tracked_artists" VALUES('00000017-1111-4111-8111-111111111111','Sample Band','2026-07-01T12:00:00+00:00','2026-07-01T12:00:01.500000+00:00',NULL);
COMMIT;