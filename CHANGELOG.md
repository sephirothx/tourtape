# Changes

## Unreleased

- The image also runs on 64-bit ARM computers, such as a Raspberry Pi with a 64-bit system. The commands stay the same.
- Missing covers get an Add album button too: for an album by the artist on tour, or else by the original artist.
- Missing songs that Lidarr lists no album for are looked up in MusicBrainz, and Lidarr can add just that album, with its artist if needed, or everything by that artist. MusicBrainz is asked only while Lidarr is set to Ask.
- To do, Missing is shorter: a card for each artist, and one line for each song with its album, how often it was played and one button. Tap a song's title to choose a track from your library or to ignore the song. Ignoring can be undone at once, and the page stays where it is.
- Add All and Ignore All under To do, Missing do the same for a whole tour, or for all artists. A pop-up lists the albums first, to tick those that Lidarr should get.
- Lidarr now really searches for the albums you add. Before, it often only monitored them, if it had the artist but not the album, or if the artist was new. Tourtape checks that the search took place, and Activity says so. If there was none, To do offers Search again, also for albums that you added before the update.
- A mistyped address of Lidarr, such as one with two dots in a row, gets an answer instead of an error page.
- After Lidarr downloaded an album that you added, its songs join the tour playlist soon after Plex has them. Before, that waited for the next check or a rebuild.
- Checks and rebuilds no longer wait for an address of Plex that doesn't answer, if another one does.
- To do says why a song has no Add album button, and asks who an unclear original artist is.
- Covers are marked in the same words everywhere, such as "Bob Seger cover · Garage Inc."
- Settings, Your choices stays where it is after you take a choice back.
- Some choices no longer rebuild tour playlists that stay the same: ignoring a missing song on its own page, None of these for an original artist, and the Better matches setting.
- A song no longer counts as gone when something else is removed from a large Plex library during a check.
- Scheduled checks go on after the clock of your server is corrected by several days.
- Each tour has statistics: how many of its songs come from each album, and four numbers, such as how many songs were played at every show. After the update, Tourtape looks through your library once more for this.
- The page of a tour has a smaller header and icon buttons. Play in Plexamp is the round one. If Plexamp doesn't answer, a message says what to do.
- A missing song on a tour's page has one small button, Missing. It leads to choosing a track from your library.
- The sidebar shows which version you run, next to the name Tourtape. The image `edge` says so there, with the number of changes since the last release. A click opens Settings, About.
- A device that isn't signed in can no longer fill Tourtape's memory or disk with a huge form.
- If the clock of your server is set back, the wait after wrong passwords doesn't get longer.
- After an update, browsers load the new styles at once. Before, pages could look broken for a while.
- Pages open a little faster on Linux, and so in the image.

## 0.1.0

The first release with a number.

- Tour playlists in Plex for the latest tour of each tracked artist, kept up to date by scheduled checks: every day, every few days or weeks, or only when you start one
- Missing songs, and album requests to Lidarr
- Your own choice of the track for a song
- Activity, which lists checks, playlists, your own changes and album requests
- Settings, About shows the version. Tourtape can look for new ones once a day, if you turn that on.
- The image `latest` is now the newest release. Use `edge` to get every change at once.
