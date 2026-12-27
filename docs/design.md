# Agreed design

Decided with Stefano on 2026-12-26. A spec issue will expand this. The terms are defined in the [glossary](../GLOSSARY.md).

## Tours and playlists

- Tourtape checks tracked artists once a day and rebuilds the tour playlist of each one's latest tour when it changed. A new tour gets a new playlist, and the old one stays.
- A tour playlist appears with the tour's first show that has a setlist.
- Its name is `{Artist} – {Tour} ({Year})`, and it belongs to the user's own Plex account.
- The typical set is worked out over the whole tour, not over recent shows only.
- Medleys are split into their songs.
- Solos and jams, such as "Drum Solo", are left out of both the playlist and the missing songs, unless the library has a track with that exact title by that artist.

## Matching

- setlist.fm gives only song titles, so songs are matched by title and artist.
- The artist's own recording comes first. For a cover, the original artist's recording is used if there is none.
- With several versions, the earliest studio album wins. Live albums and compilations are a last resort.
- Decided by Stefano on 2026-12-27 in [#27](https://github.com/sephirothx/tourtape/pull/27): capitals, apostrophes, "(Remastered)", "&" for "and", and "Part II" for "Part 2" don't count as differences, so the studio version wins over a live one with the exact title. With any other difference, such as accents, the exact title wins first.

## Choices in Settings, Playlists

Decided by Stefano on 2026-12-27 in [#31](https://github.com/sephirothx/tourtape/issues/31). The defaults are the rules above.

- **Songs outside the typical set:** Include (default) or Leave out. Left out, they stay on the tour page and don't count as missing.
- **Covers:** Use the original (default) or Count as missing.
- **Version:** Earliest studio album (default) or Latest release. Only the order of the dates changes: the title and the kind of album still come first. It doesn't change which album Lidarr is asked for.
- **Playlist name:** `{Artist} – {Tour} ({Year})` until the user changes it. Existing playlists keep their names.
- Changing one of the first three rebuilds the current tour playlists at once.

## Original artists by name, and solos

Decided by Stefano on 2026-12-27 in [#32](https://github.com/sephirothx/tourtape/issues/32).

- **Original artist without a MusicBrainz ID in setlist.fm:** Tourtape looks for the name in the library. If one library artist has it, their recording is used, as for other covers. If several fit, or it is doubtful, nothing is guessed: the user chooses next to the song, or picks "None of these". The choice counts for that name on every tour and can be changed. An ID from setlist.fm always wins over the name.
- **Solos:** a title with an instrument followed by "solo", such as "The Edge Guitar Solo", is matched only exactly. Without a track by that artist with exactly that title, it is left out and not listed as missing.
- **Songs that include a solo** (decided by Stefano on 2026-12-28): "Song (incl. Drum Solo)" counts as "Song". "Song (Drum Solo)" is still a solo. Not decided by him, but treated the same: "with", "w/" and "feat." in brackets.

## Missing songs and Lidarr

- Every missing song is listed.
- The Lidarr setting is Off, Ask or Automatic. The default is Ask: the user approves each album request.
- Missing covers are only listed. They never lead to an album request.

## Web pages

- They should feel like the \*arr apps, with a collapsible sidebar and dark and light themes. PlexCache-D (MIT) is the model for the setup wizard and for Settings with tabs and search.
- The setup wizard covers the media server, the setlist.fm key, Lidarr (optional), sign-in, and the first tracked artists. Each connection has a test. A new setlist.fm key can be refused for about a minute, so the test should say that.
- The user chooses how to sign in: a Tourtape password, their media server account, or either.
- The user can switch views, and Tourtape remembers the choice: the artists page as cards or a table, and the tour page as a setlist sheet or a song table.
- The pages are meant for the home network and Tailscale, not the public internet.
- The clickable mockup is on the `prototype/interface` branch.

## How it runs

- Written in Python, in one container on Stefano's home server.

## First version

Tracked artists, daily tour playlists, setup wizard, sign-in, missing songs, and Lidarr with Off and Ask.

**Later:** Automatic, past tours, building a tour by hand, notifications, other media servers.
