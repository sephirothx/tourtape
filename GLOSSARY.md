# Tourtape

Turns the concerts of artists you follow into playlists made from music you own.

## Artists and concerts

**Library artist**:
An artist with music in the connected music library.
_Avoid_: Available artist

**Tracked artist**:
A library artist whose tours the user chose to follow.
_Avoid_: Monitored artist, followed artist, favourite

**Show**:
One concert by one artist on one date.
_Avoid_: Gig, event, concert

**Setlist**:
The songs played at one show, in order. Recorded intro and outro music is not part of it.

**Tour label**:
The tour name setlist.fm gives a show. A show has one or none.

**Tour**:
All shows of one artist with the same tour label. A show without a label belongs to no tour.
_Avoid_: Leg, concert series

**Latest tour**:
The tour of an artist's most recent labelled show, whether or not it is still running.
_Avoid_: Current tour, active tour

## Checks

**Check**:
Looking at the newest shows of all tracked artists, and rebuilding the tour playlists that changed.
_Avoid_: Scan, sync, update

**Scheduled check**:
A check that Tourtape starts by itself, every so many days or weeks.
_Avoid_: Daily check, automatic check

## Playlists

**Tour playlist**:
The one playlist kept for a tour: its typical set, followed by its other songs unless the user leaves those out.
_Avoid_: Setlist playlist, concert playlist

**Typical set**:
The songs an average show of the tour would have: as many as a show usually has, the most-played ones, in their usual order.
_Avoid_: Average setlist, standard set

**Other songs**:
Songs played on the tour that are not in the typical set, most-played first.
_Avoid_: Rarities, extras

**Statistics**:
A few numbers about a tour, and how many different songs of it come from each album. A song counts for the earliest studio album with it by the artist on tour, or else for another of their albums. A missing song counts for the album that Tourtape offers to add.
_Avoid_: Stats, insights

**Rebuild**:
Replacing a tour playlist's contents with what the tour's setlists say now.
_Avoid_: Sync, refresh

## Matching

**Match**:
The track in the library chosen for a song in a setlist.

**Choice**:
The track the user picked for a song, or that they ignore it. It counts on every tour of the artist who plays the song.
_Avoid_: Override, manual match

**Ignored song**:
A song the user left out of the tour playlist and the missing songs.
_Avoid_: Hidden song, skipped song

**Better match**:
A track that Tourtape would now match by itself, and that wasn't in the library when the user made their choice.
_Avoid_: Upgrade, replacement

**Cover**:
A song the artist played that another artist originally recorded.

**Original artist**:
The artist who first recorded a cover. If setlist.fm gives only their name and it isn't clear which library artist that is, the user chooses.
_Avoid_: Covered artist, composer

**Missing song**:
A song that belongs in the tour playlist but has no match.
_Avoid_: Unmatched track, wanted track

## Versions

**Release**:
A version of Tourtape with a number of its own, such as 0.1.0.
_Avoid_: Stable version

**Edge**:
Tourtape with every change since the last release, before the next one. Its version is that release and the number of changes since, such as 0.1.0+12.
_Avoid_: Nightly, beta, development version

## Connections

**Media server**:
The program that holds the music library and the tour playlists.

**Album request**:
Asking Lidarr to get the album that holds a missing song. If Lidarr doesn't have the album or its artist, it adds them.
_Avoid_: Download, grab
