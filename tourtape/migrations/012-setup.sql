-- Whoever connected a media server before there was a setup wizard has finished setup.
INSERT INTO settings (key, value)
SELECT 'setup_reached', '"finished"' WHERE EXISTS (SELECT 1 FROM settings WHERE key = 'media_server');
