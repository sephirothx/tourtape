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

**Rebuild**:
Replacing a tour playlist's contents with what the tour's setlists say now.
_Avoid_: Sync, refresh

## Matching

**Match**:
The track in the library chosen for a song in a setlist.

**Cover**:
A song the artist played that another artist originally recorded.

**Original artist**:
The artist who first recorded a cover. If setlist.fm gives only their name and it isn't clear which library artist that is, the user chooses.
_Avoid_: Covered artist, composer

**Missing song**:
A song that belongs in the tour playlist but has no match.
_Avoid_: Unmatched track, wanted track

## Connections

**Media server**:
The program that holds the music library and the tour playlists.

**Album request**:
Asking Lidarr to add the album that holds a missing song.
_Avoid_: Download, grab
