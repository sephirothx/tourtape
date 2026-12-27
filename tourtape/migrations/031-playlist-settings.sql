-- The choices in Settings with which the tour's songs were last looked for, as JSON. They tell
-- which songs were left out, and whether a song came or went only because of another choice.
-- NULL if that was before there were any choices, or if it never happened.
ALTER TABLE tours ADD COLUMN made_with TEXT;
