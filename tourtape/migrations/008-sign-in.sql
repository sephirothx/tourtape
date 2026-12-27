-- Browsers that are signed in. The browser holds the key, and only its hash is kept here.
CREATE TABLE sessions (
    key_hash TEXT PRIMARY KEY,
    expires_at TEXT NOT NULL,
    -- The media server account that was last signed in to in this session, and when.
    account_id TEXT,
    account_seen_at TEXT
) STRICT;

-- Sign-ins at the media server that a browser started and hasn't finished.
CREATE TABLE media_server_sign_ins (
    key_hash TEXT PRIMARY KEY,
    page TEXT NOT NULL, -- Where it was started, and the only place where it counts.
    place TEXT NOT NULL, -- The device's address. Each may have only a few.
    sign_in_id TEXT, -- NULL until the media server has answered. So is the next one.
    url TEXT,
    started_at TEXT NOT NULL
) STRICT;

-- Its successor is the table above.
DELETE FROM settings WHERE key = 'media_server_sign_in';
