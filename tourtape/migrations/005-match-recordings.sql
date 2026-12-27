-- Which recording a match is, for the tour page.
ALTER TABLE matches ADD COLUMN album TEXT;
ALTER TABLE matches ADD COLUMN by_original_artist INTEGER NOT NULL DEFAULT 0;
-- The matches so far were found with the exact title only, so look again.
UPDATE tracked_artists SET rebuild_request = lower(hex(randomblob(8))) WHERE read_at IS NOT NULL;
