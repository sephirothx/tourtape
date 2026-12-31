# Agreed design

Decided with Stefano on 2026-12-26. A spec issue will expand this. The terms are defined in the [glossary](../GLOSSARY.md).

## Tours and playlists

- Tourtape checks tracked artists on a [schedule](#schedule), once a day by default, and rebuilds the tour playlist of each one's latest tour when it changed. A new tour gets a new playlist, and the old one stays.
- A tour playlist appears with the tour's first show that has a setlist.
- Its name is `{Artist} – {Tour} ({Year})`, and it belongs to the user's own Plex account.
- The typical set is worked out over the whole tour, not over recent shows only.
- Medleys are split into their songs.
- Solos and jams, such as "Drum Solo", are left out of both the playlist and the missing songs, unless the library has a track with that exact title by that artist.

## Schedule

Decided by Stefano on 2026-12-30 for [#45](https://github.com/sephirothx/tourtape/issues/45).

- **Scheduled checks** run every X days or weeks (his idea) at a chosen time, for weeks also on a chosen weekday. There are no months, as every 4 weeks comes close, and no cron.
- **They can be turned off.** Then only Check now checks.
- **After an update** everyone keeps a check every day at the time they had.
- **The rhythm is fixed:** the count starts when a new schedule is saved. Neither a missed check nor Check now moves it.
- **A missed check** is made up for by one check as soon as Tourtape is back, whatever the interval.
- **A running tour** is still read again after a week. With checks a week or more apart, that is usually at every check.
- **The term** is "scheduled check", no longer "daily check".

Not decided by him: X goes up to 99. The first check is at the next moment that fits, so a time that has passed today doesn't count. Changing only the time also starts the count again. Turning checks off keeps the rest of the schedule, and turning them on again makes up for nothing. A check that fails isn't tried again before the next one, as before, which can now be weeks away.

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

## Choosing tracks from the library

Decided by Stefano on 2026-12-29. It is for songs that the library has under another title, such as "200 по встречной" by t.A.T.u.

- **Choose from my library:** on the tour page, the button **Missing** next to a song leads there (since [#64](https://github.com/sephirothx/tourtape/issues/64)). On the Missing page it is below the song's title, or is the main button of a song without an album. On the tour page, one **Fix matches** button adds a link next to every other song, to change its match. The confirmation of an album request asks whether the song is there under another title.
- **The page for choosing** first suggests a few likely tracks of the artist and, for a cover, of the original artist. It can show all of their tracks, and search the whole library. For sorting the suggestions only, Cyrillic is compared by its sound. Nothing is matched by itself through that.
- **A choice** is about a song by the artist on tour, and counts on all of their tours. It doesn't count when another artist plays that song. The user can take it back with **Let Tourtape decide**.
- **What it remembers:** the exact track, and its title and artist. That recording is used while it exists, whatever the Version and Covers settings say. If it is gone, Tourtape looks for that title by that artist, first on the same album and then with the usual rules.
- **Ignore:** the song is left out of the tour playlist and of the missing songs. It stays on the tour page, marked as ignored. This works for songs that the library has, too.
- **Better match:** a track that Tourtape would match by itself now, and that wasn't there when the user chose. The setting **Better matches** in Settings, Playlists says what happens:
  - **Ask me** (default): it is listed under Better matches with **Use it** and **Keep mine**. The user's track stays in the playlist meanwhile. After Keep mine, the same track isn't offered again.
  - **Use them automatically:** it replaces the choice at the next check, and Activity says so.
  - Ignored songs are left alone.
- **To do** in the sidebar has two parts, Missing and Better matches. Its number is what waits for the user in both. The chosen and ignored songs are listed in Settings, Your choices.

Assumed, and told to Stefano, who didn't object: a choice rebuilds the tour playlist at once, unless it only ignores a missing song. If neither the chosen track nor its title is there any more, the song is missing, and the choice is kept. An ignored song still counts for how many songs a show usually has. Solos that are left out can't be chosen.

Not decided by him: looking on the same album first, because Plex can give a recording a new ID. Using a better match ends the choice, so Tourtape decides from then on. A track that only got a new ID in Plex, with the same title on the same album, isn't a better match.

## The page of a tour

Decided by Stefano on 2026-12-31 for [#64](https://github.com/sephirothx/tourtape/issues/64), from mockups.

- **The header** has the artist, the tour and the dates as three separate elements. The state, such as "On tour", comes after the dates and doesn't take a line of its own.
- **The buttons** are a round one for Play and icons with a label for the rest. They keep together at every width.
- **What Plexamp needs** is shown only when Play doesn't work, as a toast.
- **A missing song** has one small button that says Missing, next to its share of the shows. It replaces the label and the button Choose from my library.
- **"Based on X shows with a setlist"** isn't at the top.

Told to Stefano, who didn't object: on a phone Tourtape can't see whether Plexamp started, so what it needs stays there in small print at the bottom. "Based on X shows" is next to the credit of setlist.fm. The dates are short. The title of a missing song is paler, without a line through it. The choice between sheet and table is one joined control.

Not decided by him: while a rebuild runs, its button stays in place but can't be pressed. An artist who isn't tracked has the button Track in words.

## Statistics of a tour

Decided by Stefano on 2026-12-31 for [#65](https://github.com/sephirothx/tourtape/issues/65), from mockups.

- **Under the songs** are four numbers (songs a show, different songs, played at every show, covers) and the songs by album: one strip with a piece for each album, and a list below it. Tapping an album shows its songs.
- **Different songs** are counted, not how often they were played.
- **A song counts for** the earliest studio album in the library that has it, also if it is left out of the playlist. A missing song counts for the album that Tourtape offers to add.
- **Songs without such an album** are in two rows, Covers and Other.

Told to Stefano, who didn't object: "songs a show" is the length of the typical set. The eight albums with the most songs have a colour, and the others share one. Ignored songs count.

Not decided by him: a song that is on no studio album counts for the single, compilation or live album that has it. A track that he chose for a song changes its album only if it has another title, if the song's title fits several songs, or if the track is by someone else. In the last case the song is under Covers or Other. After Stop tracking, or if the user ignores it, a song that isn't in the library is under Other (a cover under Covers), as Tourtape looks for no album then. An album that Tourtape offers counts as the one in the library with the same title, and one by the original artist leaves the song under Covers. Two albums with the same title are told apart by the year. A missing song outside the typical set that is left out of the playlist is under Other, because Tourtape doesn't look for its album.

Nothing more is asked of setlist.fm. The table `song_albums` holds the titles of the songs once more, next to their albums.

## Missing songs and Lidarr

- Every missing song is listed.
- The Lidarr setting is Off, Ask or Automatic. The default is Ask: the user approves each album request.
- A missing cover can lead to an album request too, see below.

## The Missing page

Chosen by Stefano on 2026-12-30 from mockups. He wants it to look clean: little text, and no lines that wrap.

- **A card for each artist,** in the order of their most-played song. Within a card, the most-played song comes first.
- **A row for each song** has the same columns everywhere: song, album, share of the shows with a bar, and one button. A narrow screen has the album below the song. What doesn't fit ends in "…".
- **Tapping a song** shows the rest: whose cover it is, details of the album or why none was found, the question who an unclear original artist is, Choose from my library, and Ignore.
- **Ignore** is there for every song. **Undo** brings the song back at once. Neither changes a playlist, so nothing is rebuilt. Later, Settings, Your choices does.
- **The message with Undo** is a small bar at the bottom, in the colours of the page. It can be closed, and goes away after 10 seconds, but not while it is pointed at or has the keyboard's focus. Chosen by Stefano on 2026-12-31.
- **The page stays where it is** after Ignore and Undo, as only the list changes. The same goes for the list under Settings, Your choices.
- **Add All and Ignore All** are at the top for the whole list, and next to each artist for theirs.
- **A spinning icon** next to the artist's name says that Tourtape still checks what they miss.
- **Adding albums** opens a pop-up, not another page. It lists the artist's albums that can be added, with a Select All. From a song, only its album is ticked. From Add All, all are. The explanation is only that Lidarr downloads whole albums.
- **Everything by a new artist:** a checkbox below their album has Lidarr get all their albums.
- **Already have this song? Browse library** in the pop-up leads to the tracks of the library.

Not decided by him:

- An artist whose songs were never looked for has a card without songs, "Not checked yet". More than three of them share one. The icon is left out while something is wrong, as the page says so then.
- A song leaves the list as soon as its track is chosen, before the playlist is rebuilt.
- The small arrow says that a song can be tapped.
- Add All is there only for two albums or more, and Ignore All for two songs or more. With one artist on the page, the buttons at the top are left out.
- Ignore All leaves out songs whose album Lidarr gets or has already. It asks nothing first, as there is Undo.
- The pop-up also says if an artist isn't monitored in Lidarr, as Lidarr searches only once then.
- Everything by a new artist is never ticked beforehand, not by Select All or Add All either, as that can be a lot. It is what their metadata profile allows, now and in future. If Lidarr has the artist by then, nothing is sent and the page says so.
- On a phone the pop-up slides up from the bottom. Without scripts, or in a new tab, the same choice is a page.
- Several albums are asked for in the background, one after the other. What goes wrong with one is shown at its songs and in Activity. If Lidarr is turned off or the user signs out in between, the rest isn't sent, and Activity says so.
- Undo lets Tourtape decide again, so a track that was chosen before and is gone from the library isn't remembered.

## Albums for covers and for unlisted songs

Decided by Stefano on 2026-12-30 in [#55](https://github.com/sephirothx/tourtape/issues/55). Until then, covers never led to an album request.

- **Covers:** an album by the artist on tour comes first, then one by the original artist. With Covers set to Count as missing, only the first counts. That stays one setting for all artists.
- **Albums that Lidarr doesn't list**, because of its metadata profile or because it lacks the artist: Tourtape looks in MusicBrainz, for all missing songs. Lidarr gets that one album, with its artist if need be. Its profiles are never changed.
- **A new artist** gets Lidarr's default folder and quality profile. Nothing else by them is monitored.
- **Nothing is sent** until the user confirmed the artist, the album and its type. MusicBrainz is asked only while Lidarr is set to Ask.
- **To do** says why a song has no button, and asks who an unclear original artist is, like the tour page.
- **Marking covers:** one line under the title, such as "Bob Seger cover · Garage Inc.". The setlist sheet, the song table and To do, once a song is tapped, use the same words.

Not decided by him:

- An album from MusicBrainz counts only if more than half of its official editions have the song. Otherwise only special ones may have it, and Lidarr could get one without it.
- The usual order holds, so a single comes before a compilation.
- Only official albums credited to that artist alone count.
- An answer without an album is asked for again after a week. An album that was found stays, unless Lidarr turns out not to know it. It then doesn't count for a week, so the next best one gets a chance.
- MusicBrainz gets at most one request a second. It often turns most requests away, whoever asks. Tourtape then tries again every two seconds, keeps what was answered so far, and does other work in between. After 60 refusals in a row it says so on the page and tries once a minute, with another song each time. If MusicBrainz can't be reached or refuses to answer at all, the wait grows up to 15 minutes. It is told the address of this repository, as it wants a contact from every app.
- If the user wasn't told that the artist is new in Lidarr, because they were removed there just now, nothing is sent.
- Two albums by the same new artist can be asked for together. But while Lidarr is still adding an artist, no further album by them can be, because Lidarr would drop it. That is different if it gets everything by them. Nothing is sent and the page says to try again in a few minutes.
- Lidarr's default folder is its first usable root folder with default profiles. Without one, nothing is sent and the page says so.
- A cover by an original artist without a MusicBrainz ID, as Plex couldn't match them, is looked for only among the albums of the artist on tour.

## Whether Lidarr searches

Decided by Stefano on 2026-12-31, after albums were monitored in Lidarr but not searched for: if Lidarr never shows a search, Tourtape tries once more by itself. If that fails too, it says so, and the user decides with Search again.

What Lidarr does, by its source code (3.1.6 to 4.0.0):

- "Search for new album" is only a flag. It counts at the next scan of that artist's folder. Adding an album to an artist that Lidarr read lately scans the folder without the artist, so nothing is searched.
- For a new artist, the search comes after a scan of the whole music folder. If "Rescan Artist Folder after Refresh" isn't set to Always, it may never come.
- A search before Lidarr has read the album's editions turns down releases, as it doesn't know how long the album is.

Not decided by him:

- Tourtape sets no such flag. It asks for the search itself, once Lidarr has read the album. If Lidarr missed the album while it read the artist, Tourtape has it read the album first.
- A search counts once Lidarr has a new time for the last search of the album. It has none if no indexer was asked. More files of the album than before the request count too.
- Lidarr can lose a change to an album while it reads the artist. Tourtape waits for that, for up to an hour, and sets the album again once if it was lost. It can't tell that from a user who stops monitoring the album in Lidarr in those first minutes.
- A search that waits or runs in Lidarr is never started again. The second one comes a minute after the first at the earliest. In rare cases that can be a search too many: if Lidarr restarts during a search, or if its daily refresh of all artists reads this one at that very moment and loses the time of the search.
- Everything by a new artist is left to Lidarr, as one search. If nothing shows after an hour, Tourtape asks for the chosen album once.
- Otherwise nothing is searched if the album was removed or isn't monitored any more, or if a day has passed. After that, Tourtape says that it doesn't know. If it was off itself, it looks once more first.
- With many albums at once, Tourtape looks at each less often, so that Lidarr isn't kept busy.
- After the update, the last request for each album is looked at once. If Lidarr never searched for it, To do has Search again. Nothing is searched without the user.

## When an album arrives

Decided by Stefano on 2026-12-31:

- Songs on an album that the user asked for should be matched as soon as possible, not only at the next check.
- Tourtape polls. A webhook can come later: Lidarr's would only tell that Lidarr has the files.
- It asks only the media server, and no longer Lidarr first whether it has the files. That is simpler, and quicker by one round of waiting.
- It looks every 5 seconds for 2 minutes, every 20 seconds until 5 minutes, every minute until 15 minutes, every 5 minutes until 2 hours, and every hour until 3 days. After that, only a check or a rebuild finds the songs.

The first version took 29 to 70 seconds from the button to the tour playlist, for four songs on Stefano's server. About 15 of these were pauses of Tourtape. Most of the rest was Lidarr's search, which waits for the slowest indexer.

Not decided by him:

- It starts once Lidarr has searched, as shown there.
- Tourtape compares all tracks of the album's artist with its last look. Each change asks for a rebuild, also the first look, as the scan can be over by then. So it doesn't matter how the media server spells the album, or that it adds an album in parts. One look serves all albums by the same artist.
- A change also starts the times above again, as more of the album can follow.
- For an artist who isn't in the library yet, each look reads all artists. After that, Tourtape reads them for no such artist again until ten times as long as it took has passed, or until its copy is 5 minutes old.
- Nothing is asked while none of the songs that Tourtape would get from the album is missing, so it goes on if the user takes back that they ignore one. It doesn't notice if the album is removed from Lidarr, or if Lidarr is off.
- If the media server is away, it is asked once a minute at most.
- An album whose search was confirmed before the first version waits for the next check.
- With many albums at once, each is looked at less often. A rebuild that failed waits as usual.
- A song by another artist on tour that is on the album too can still wait for the next check.
- Plex lists every address of its server, also those that nobody can reach from Tourtape's container. Tourtape tries all at once and prefers those at home. Once one answers, the better ones get only one more second.

## Activity

Decided by Stefano on 2026-12-30 in [#44](https://github.com/sephirothx/tourtape/issues/44).

- **What it records**, besides checks and album requests: the work of Tourtape outside of a check (first tours, rebuilds, and their failures), and what the user does with artists and songs.
- **Only in Logs:** changed settings and connections, by name and never with their value, and failed sign-ins.
- **One list** in the order of time, with buttons to show one kind alone: Checks, Playlists, Your changes, Albums.
- **How long:** 30 checks, 100 album requests, 200 entries about playlists and 200 about the user's changes, so that no kind pushes out another.
- **A choice and the rebuild after it** are two entries, because one rebuild can follow several choices.
- **Links:** the artist leads to their tour, and a song to the page where its track is chosen.
- **Rebuilds that changed nothing** aren't listed. The same failure in a row is one entry with a count.
- **Existing installations** start to record at the update. Nothing is made up for the time before.

Not decided by him: a missing or refused setlist.fm key is no entry, because Activity shows a notice about it anyway. A failure that goes on stays at the time when it began. The choice of an original artist counts for a name, so its entry names the artist on whose page it was made. The first tour and its playlist are one entry.

## Web pages

- They should feel like the \*arr apps, with a collapsible sidebar and dark and light themes. PlexCache-D (MIT) is the model for the setup wizard and for Settings with tabs and search.
- The setup wizard covers the media server, the setlist.fm key, Lidarr (optional), sign-in, and the first tracked artists. Each connection has a test. A new setlist.fm key can be refused for about a minute, so the test should say that.
- The user chooses how to sign in: a Tourtape password, their media server account, or either.
- The user can switch views, and Tourtape remembers the choice: the artists page as cards or a table, and the tour page as a setlist sheet or a song table.
- The pages are meant for the home network and Tailscale, not the public internet.
- The clickable mockup is on the `prototype/interface` branch.

## Icon

Decided by Stefano on 2026-12-29 for [#43](https://github.com/sephirothx/tourtape/issues/43). The design of the logo, the red line-drawn cassette, stays as it is.

- **Browser tab, sidebar, sign-in and setup:** the logo, unchanged, also at the smallest size.
- **Phone home screen:** a square icon with the cassette in very dark red, on a gradient from the accent of the dark theme to the accent of the light theme. It should convey the app's accent colour.
- **Unraid:** the same square icon, with rounded corners.
- **GitHub's link preview:** the logo, the name, and "Turn the concerts of artists you follow into playlists made from music you own."
- **No installable Android app:** Chrome wants HTTPS for that, and Tourtape normally runs without it.

Not decided by him: no PNG for the browser tab, so Safari before version 26 shows no icon there, the pixel sizes, and the folder `artwork/` for what the pictures are drawn from.

## Versions

Decided by Stefano on 2026-12-29 for [#49](https://github.com/sephirothx/tourtape/issues/49). What the sidebar shows is in the [next section](#the-version-in-the-sidebar).

- **Numbers** have three parts and start at 0.1.0.
- **A release** is made by merging a pull request that changes the number. The image that was tested is the one released.
- **Images:** `latest` is the newest release, and `edge` is every merge into `main`. A release also has its full number, such as `0.1.0`, but no shorter one.
- **Release notes** are written in `CHANGELOG.md`. Each pull request with a new feature or a fix adds its own, in a section for what isn't released yet (decided on 2026-12-30).
- **A release has a pull request of its own**, which only raises the number and gives that section its name (decided on 2026-12-30). The first release is an exception.
- **Settings, About** shows the version, and has the switch for looking for newer ones. It is off by default. If there is one, a small mark appears next to Settings in the sidebar.

Told to him, without objection: `sha-` images stay, GitHub is asked once a day, and fixes of Python and Debian reach users of `latest` only with a release.

Not decided by him: no check enforces that a release has a pull request of its own. Asking at once when the switch is turned on, and again after an hour if that fails. Tags in Git start with `v`. A number counts as released once it has a tag, so merging the change that brought all this releases 0.1.0. Below 1.0, the middle number also goes up if users have to do something. About shows the commit too, because `edge` has the number of the last release.

### The version in the sidebar

Decided by Stefano on 2026-12-31 for [#75](https://github.com/sephirothx/tourtape/issues/75), from mockups.

- **A release** shows its number next to the name Tourtape, small and pale.
- **`edge`** shows "edge" in a small frame there, slightly more visible. Below the name, in the style of a release, is `0.1.0+12 (748a2f2)`: the last release, the number of changes since, and the commit.
- **No `v`** before a number.
- **Not shown** on a phone or while the sidebar is collapsed.
- **Clicking it** opens Settings, About.

Told to him, without objection: an image can't know the name it was pulled by, only that it was built after a release. So a release that was pulled as `edge` looks like any release. Someone who is signed out doesn't see the version. The mark for a newer version stays next to Settings, on `edge` too. There, About names the number of changes, links to the changelog of that build, and says "There is no newer release" instead of "You have the newest version". A run from source looks like a release. The pictures of the README always show 0.1.0.

Not decided by him: the workflow counts the changes, as one for each merge since the tag of the number. A number without a tag has none, because that build becomes the release. An image that someone builds without this count looks like a release, as before.

## How it runs

- Written in Python, in one container on Stefano's home server.

**The image for ARM**, decided by Stefano on 2026-12-30 for [#57](https://github.com/sephirothx/tourtape/issues/57):

- **64-bit ARM only**, besides x86-64. For 32-bit, two packages have no ready-made version.
- **Built on GitHub's own ARM machines.** It passes all tests of the image before it is published.
- **If ARM fails**, nothing is merged or released, for x86-64 either.
- **All image names work on both.** 0.1.0 stays as it is, so `latest` gets ARM with the next release.
- **Two helper names** for each commit, ending in `-amd64` and `-arm64`, from which the shared names are put together.

## First version

Tracked artists, daily tour playlists, setup wizard, sign-in, missing songs, and Lidarr with Off and Ask.

**Later:** Automatic, past tours, building a tour by hand, notifications, other media servers.
