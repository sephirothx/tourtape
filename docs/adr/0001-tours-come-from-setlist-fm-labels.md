# Tours come from setlist.fm labels only

A tour is the set of an artist's shows that carry the same setlist.fm tour name. A show without a name joins no tour, and an artist with no named tour gets no playlist, because a guessed tour is worse than a visible gap.

## Considered options

- **Group unnamed shows by date, or use the last 12 months:** always gives a playlist, but not a real tour.
- **MusicBrainz tour series:** has links between shows and tours, but coverage was patchy for the six bands checked on 2026-12-26.
- **Bandsintown and Songkick:** no API access for hobby projects.

## Consequences

- setlist.fm gives a tour only a name. Its dates are those of its first and last known show, so Tourtape cannot know for certain that a tour is over.
- Labels are entered by fans and can be missing or wrong. Building a tour by hand is the planned way to fix that.
- Data may be cached only for short periods, pages may not be scraped, and pages that show setlists must link to setlist.fm.
