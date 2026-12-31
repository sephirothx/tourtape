# Using Tourtape

Not installed yet? See [Getting started](getting-started.md).

## Setup and Settings

The first visit opens a wizard: Plex, setlist.fm key, Lidarr, sign-in, first artists. Finishing it starts the first check.

- **Every step is saved.** You can go back, stop halfway, or go on in another browser once you sign in there.
- **You can go on without a setlist.fm key or Lidarr**, for example while a new key doesn't work yet. Without a key, Tourtape finds no tours.
- **Once your music library is chosen**, the other pages work too, and remind you that setup isn't finished.
- **Afterwards everything is in Settings**, with a search. Saved keys and passwords can be replaced, but are never shown.
- **A new key or Lidarr address that fails its test** is kept, so you can test it again. Until it passes, the earlier one stays in use. You can also discard the new one.

## Scheduled checks

A check looks at the newest shows of each tracked artist. It runs every day at 04:00 until you choose otherwise under Settings, Schedule. **Check now** does the same at once.

- **You can choose** every so many days or weeks, the weekday for weeks, and the time. For about once a month, take every 4 weeks.
- **A change starts the count again**, with the next day that fits. Check now doesn't move the scheduled checks.
- **Off:** only Check now looks for new shows. Songs that arrived in your library join at Check now or a rebuild, and those on an album that you added through Lidarr soon after they arrive. Only Check now then uses better matches by itself. An artist you start to track is still read at once.

- A check reads a whole tour again only if one of the newest shows changed, or after a week while the tour is running.
- Songs that arrived in your library since the last check join the playlists.
- If Tourtape was stopped or the computer slept at that time, one check runs as soon as it is back. The next one is on its planned day.
- If setlist.fm or Plex can't be reached, or the daily limit of setlist.fm is reached, the playlists stay as they are. Artists who had no turn go first next time. If your checks are far apart, press Check now instead of waiting for the next one.

## Activity and Logs

**Activity** is one list of what happened, newest first. The buttons above it show one kind alone:

- **Checks:** what the last 30 checks did.
- **Playlists:** what Tourtape did with tours and tour playlists outside of a check, such as the first tour of an artist you just tracked, or a rebuild after you chose a track. A rebuild that changed nothing isn't listed. A failure that repeats is one entry that says how often it happened.
- **Your changes:** artists you started or stopped tracking, tracks you chose, songs you ignored, and your answers about better matches and original artists. The song leads to the page where you can change your choice.
- **Albums:** the last 100 album requests.

Of Playlists and of Your changes, the newest 200 entries each are kept. They begin with the version of Tourtape that added them.

**Logs** shows the newest 500 technical entries since the start. They also say which setting was changed, but not to what, and when a sign-in failed. Keys and tokens are removed from them.

## Tour playlists

Each tracked artist's latest tour gets one playlist in your Plex account, named like `Sample Band – Sample Tour (2026)`: the typical set, then the other songs.

- **You choose how it is made** under Settings, Playlists: whether the other songs are in it, whether a cover may use the original artist's recording, which release wins, and the name. A change rebuilds the playlist of each tracked artist's latest tour at once. Only a new playlist gets a changed name.
- **Tourtape owns it.** A rebuild replaces its contents, so copy it before you edit it. You can rename it.
- Tourtape never changes a playlist that it didn't create, not even one with the same name.
- If you delete it in Plex, it comes back at the next rebuild. Stop tracking the artist to prevent that; the playlist then stays as it is.
- **Songs are found by title.** Capitals, accents, punctuation, bracketed parts, "feat.", "&" for "and", and "Pt. 2" or "Part II" for "Part 2" don't keep a song from being found. Neither do the usual names of a version after a dash, such as "2011 Remaster", "Live", "Radio Edit" or "Original Mix". Anything else there makes it another song, such as a subtitle, but also "Acoustic" alone or "Spanish Version". A title that could be several songs counts as missing.
- **Several versions:** the closest title wins. Capitals, apostrophes, "(2011 Remaster)", "&" for "and" and the ways to write the number of a part don't count here: "Epic, Part II" is as close as "Epic, Pt. 2". Anything else does, such as accents, "(Single Edit)" or brackets around the part: next to "Epic, Part II", "Epic (Part 2)" is less close. Between equally close titles, a studio album wins over an EP or single, then comes a compilation, then a live album. Within the same kind, the same accents win, then the earliest release, or the latest if you chose that. An album without a date comes last either way. A track marked live or demo counts as that, whatever album it is on.
- **You can choose the track yourself** for a song that you have under another title: press **Missing** next to the song on a tour's page. Under To do, Missing, press **Choose track** (**Choose** on a phone), or tap the song if it has another button. **Fix matches** on a tour's page does the same for the other songs. You can also ignore a song there. Under To do, Missing, **Ignore** is below the song's title too, with **Undo** right after. Your choice counts for that song on every tour of the artist, and is listed in Settings under Your choices.
- **If a better match arrives** for a song whose track you chose, Tourtape asks you under To do, Better matches. Under Settings, Playlists you can have it used at the next check instead.
- **A cover** uses the original artist's recording if you have none by the artist who played it, unless you chose to count such covers as missing. It is marked, such as "The Original cover · their original, from Album".
- **If setlist.fm doesn't say exactly who the original artist is**, but only gives a name, Tourtape looks for that name in your library. If several artists have it, or it is only similar ("Beatles" and "The Beatles"), you choose next to the song on the tour page, or under To do while the song is missing. Your answer counts for that name on every tour, and you can change it there.
- **Solos and jams are left out**, and so is any title with an instrument followed by "solo", such as "The Edge Guitar Solo". They are in the playlist only if you have a track by that artist with exactly that title. A song that only includes a solo, such as "Old Whale (incl. Drum Solo)", counts as the song.
- **Play in Plexamp** starts the playlist at once. On a phone or tablet it needs the Plexamp app. It is the round button on a tour's page. On a computer, Plexamp has to be open there, with Remote Control on in its settings and on its usual port 32500. If Plexamp doesn't answer, a message says so. Plex documents neither link. Open in Plex works anywhere.

## Statistics

They are at the bottom of each tour's page:

- **Songs a show** is the length of the typical set. **Different songs** are all songs of the tour, and **played at every show** are those that no show with a setlist left out.
- **Songs by album** counts each song of the tour once, also a song that you ignore or leave out of the playlist. Tap an album to see its songs.
- A song counts for the earliest studio album in your library on which the artist recorded it, even if another version is in the playlist. If it is on no studio album, it counts for the single, compilation or live album that has it. A missing song counts for the album that Tourtape would add, if it found one and you still track the artist.
- **Covers** are songs by others that the artist has no recording of in your library. **Other** are the artist's own songs without a known album. A song for which you chose someone else's track is in one of these two.

## Lidarr

Optional. Connect it under Settings, Connections, and choose Ask or Off under Missing songs.

- **Ask:** a missing song gets an Add album button if an album with it is found. With several, the earliest studio album is offered, whichever release you prefer in playlists. Then come EPs and singles, compilations, and live albums. A pop-up then lists the artist's albums with missing songs, with this one ticked. Nothing is sent until you confirm there. Lidarr then monitors the whole albums and searches for them.
- **Whether it searched:** Activity says that Lidarr accepted the album, and then that it searched. That usually takes less than a minute, and longer if Lidarr is busy. If no search shows, Tourtape asks once more. After that, To do and Activity say so, and **Search again** is there. The usual reason is that no indexer in Lidarr has automatic search turned on. A search can also find nothing, which only Lidarr shows.
- **Once it is downloaded:** Tourtape notices it by itself and rebuilds the tour playlist, so the song usually joins within seconds of its arrival in Plex, or within a few minutes if the download took longer. Let Plex scan by itself when music is added. Tourtape looks every 5 seconds at first and then less and less, for 3 days. After that, a check or a rebuild finds the song.
- **Several at once:** under To do, Missing, **Add All** opens the same pop-up with all albums ticked, for one artist or for the whole list. **Ignore All** ignores the songs that Lidarr isn't getting, and **Undo** takes that back.
- **Covers:** an album by the artist on tour comes first, then one by the original artist. If you count covers as missing, only the first is offered.
- **MusicBrainz:** Lidarr's standard metadata profile lists only studio albums, and Lidarr may not have the artist. For songs that it lists no album for, Tourtape asks [MusicBrainz](https://musicbrainz.org/), which then sees the song's name and the artist's ID. That needs no account. An album that only some special editions have the song on isn't offered.
- **An album that Lidarr doesn't have** is added alone. Your profiles in Lidarr stay as they are. A new artist comes with it, with the default profiles of Lidarr's first usable root folder. Nothing else by them is monitored, unless you tick **Get everything by** that artist in the pop-up. Then Lidarr gets all their albums that its default metadata profile allows, now and in future. It searches for them by itself, but only after it has looked through your music folder, which can take long. If it hasn't after an hour, Tourtape asks it to search for the album you picked.
- **No button:** tap the song's title under To do to see why, for example that no album with the song was found. MusicBrainz is asked again after a week. It is often busy, so finding the albums of many songs can take a while.
- **Off:** Tourtape sends Lidarr nothing, unless you test the connection yourself, and never asks MusicBrainz.
- What Lidarr knows is asked in the background, and again with each check.
- **An artist that isn't monitored in Lidarr** stays so. Lidarr then searches once, but doesn't get the album by itself later.
- **Address:** include the URL base if Lidarr has one. A self-signed https certificate doesn't work. A changed address needs the key again, because the saved key is only sent to the address it was entered for.
