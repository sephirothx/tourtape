# Tourtape

A self-hosted web app that follows the tours of artists in your music library and keeps one playlist per tour up to date, for listening in Plexamp.

**Status:** an early version by one person, for one home so far. It runs on Unraid with a real Plex, setlist.fm and Lidarr, but newer parts, such as searching the library for a track, were only tested against stand-ins.

A setup wizard connects Plex, setlist.fm and, if you want, Lidarr. Each artist you track then gets a playlist of their latest tour in Plex, which a daily check keeps up to date. Missing, under To do, lists the songs that you don't have, and can ask Lidarr for their albums.

- [Terms](GLOSSARY.md)
- [Agreed design](docs/design.md)
- [Decisions that are hard to reverse](docs/adr/)
- [Report a security problem](SECURITY.md), in private. Anything else goes in the [issues](https://github.com/sephirothx/tourtape/issues).

Setlist data comes from [setlist.fm](https://www.setlist.fm/).

## Run it

On Unraid, follow the [guide](docs/unraid.md): install, update, backup, and what to do when you are locked out. There is no public image yet, so you build it yourself. Without a container you need Python 3.14. Once:

```sh
python3.14 -m venv .venv
.venv/bin/pip install --require-hashes -r requirements.txt
```

Then start it, and open the address that it prints:

```sh
.venv/bin/python -m tourtape
```

| Option | Variable | Default |
|---|---|---|
| `--data` | `TOURTAPE_DATA` | `data`, in the current folder |
| `--host` | `TOURTAPE_HOST` | `127.0.0.1`, so only this computer |
| `--port` | `TOURTAPE_PORT` | `8788` |
| `--hostnames` | `TOURTAPE_HOSTNAMES` | none; see [Names and https](#names-and-https) |

`TZ`, such as `Europe/Zurich`, sets the time zone of the daily check and of the times on the pages. Without it, the computer's own time zone counts.

Tourtape is meant for a home network and Tailscale, not for the public internet.

All data is in the one data folder: `tourtape.db` (settings, artists, tours, the Plex token, the setlist.fm key and the Lidarr key, so keep it private) and `pictures/` (copies that Tourtape fetches again when they are gone).

## Setup and Settings

The first visit opens a wizard: Plex, setlist.fm key, Lidarr, sign-in, first artists. Finishing it starts the first check.

- **Every step is saved.** You can go back, stop halfway, or go on in another browser once you sign in there.
- **You can go on without a setlist.fm key or Lidarr**, for example while a new key doesn't work yet. Without a key, Tourtape finds no tours.
- **Once your music library is chosen**, the other pages work too, and remind you that setup isn't finished.
- **Afterwards everything is in Settings**, with a search. Saved keys and passwords can be replaced, but are never shown.
- **A new key or Lidarr address that fails its test** is kept, so you can test it again. Until it passes, the earlier one stays in use. You can also discard the new one.

## The daily check

Once a day, at 04:00 until you choose another time under Settings, Schedule, Tourtape looks at the newest shows of each tracked artist. **Check now** does the same at once.

- It reads a whole tour again only if one of the newest shows changed, or after a week while the tour is running.
- Songs that arrived in your library since the last check join the playlists.
- If Tourtape was stopped or the computer slept at that time, one check runs as soon as it is back.
- If setlist.fm or Plex can't be reached, or the daily limit of setlist.fm is reached, the playlists stay as they are. Artists who had no turn go first next time.

**Activity** shows what the last 30 checks did, and the last 100 album requests. **Logs** shows the newest 500 entries since the start; keys and tokens are removed from them.

## Tour playlists

Each tracked artist's latest tour gets one playlist in your Plex account, named like `Sample Band – Sample Tour (2026)`: the typical set, then the other songs.

- **You choose how it is made** under Settings, Playlists: whether the other songs are in it, whether a cover may use the original artist's recording, which release wins, and the name. A change rebuilds the playlist of each tracked artist's latest tour at once. Only a new playlist gets a changed name.
- **Tourtape owns it.** A rebuild replaces its contents, so copy it before you edit it. You can rename it.
- Tourtape never changes a playlist that it didn't create, not even one with the same name.
- If you delete it in Plex, it comes back at the next rebuild. Stop tracking the artist to prevent that; the playlist then stays as it is.
- **Songs are found by title.** Capitals, accents, punctuation, bracketed parts, "feat.", "&" for "and", and "Pt. 2" or "Part II" for "Part 2" don't keep a song from being found. Neither do the usual names of a version after a dash, such as "2011 Remaster", "Live", "Radio Edit" or "Original Mix". Anything else there makes it another song, such as a subtitle, but also "Acoustic" alone or "Spanish Version". A title that could be several songs counts as missing.
- **Several versions:** the closest title wins. Capitals, apostrophes, "(2011 Remaster)", "&" for "and" and the ways to write the number of a part don't count here: "Epic, Part II" is as close as "Epic, Pt. 2". Anything else does, such as accents, "(Single Edit)" or brackets around the part: next to "Epic, Part II", "Epic (Part 2)" is less close. Between equally close titles, a studio album wins over an EP or single, then comes a compilation, then a live album. Within the same kind, the same accents win, then the earliest release, or the latest if you chose that. An album without a date comes last either way. A track marked live or demo counts as that, whatever album it is on.
- **You can choose the track yourself** for a song that you have under another title: press **Choose from my library** next to a missing song. **Fix matches** on a tour's page does the same for the other songs. You can also ignore a song there. Your choice counts for that song on every tour of the artist, and is listed in Settings under Your choices.
- **If a better match arrives** for a song whose track you chose, Tourtape asks you under To do, Better matches. Under Settings, Playlists you can have it used at the next check instead.
- **A cover** uses the original artist's recording if you have none by the artist who played it, unless you chose to count such covers as missing.
- **If setlist.fm doesn't say exactly who the original artist is**, but only gives a name, Tourtape looks for that name in your library. If several artists have it, or it is only similar ("Beatles" and "The Beatles"), you choose next to the song on the tour page. Your answer counts for that name on every tour, and you can change it there.
- **Solos and jams are left out**, and so is any title with an instrument followed by "solo", such as "The Edge Guitar Solo". They are in the playlist only if you have a track by that artist with exactly that title. A song that only includes a solo, such as "Old Whale (incl. Drum Solo)", counts as the song.
- **Play in Plexamp** starts the playlist at once. On a phone or tablet it needs the Plexamp app. On a computer, Plexamp has to be open there, with Remote Control on in its settings and on its usual port 32500. The page says so if Plexamp doesn't answer. Plex documents neither link. Open in Plex works anywhere.

## Lidarr

Optional. Connect it under Settings, Connections, and choose Ask or Off under Missing songs.

- **Ask:** a missing song gets an Add album button if Lidarr knows an album that has it. With several, the earliest studio album is offered, whichever release you prefer in playlists. Nothing is sent until you confirm. Lidarr then monitors the whole album and searches for it.
- **No button:** covers, artists that Lidarr doesn't have, and albums that it doesn't know. Its standard metadata profile knows only studio albums.
- **Off:** Tourtape sends Lidarr nothing, unless you test the connection yourself.
- What Lidarr knows is asked in the background, and again with each check.
- **An artist that isn't monitored in Lidarr** stays so. Lidarr then searches once, but doesn't get the album by itself later.
- **Address:** include the URL base if Lidarr has one. A self-signed https certificate doesn't work. A changed address needs the key again, because the saved key is only sent to the address it was entered for.

## Sign in

**Go through setup right after the first start.** Until you have chosen your music library, anyone who can open Tourtape can set it up for themselves. After that, every page needs you to sign in.

You choose between a Tourtape password, your Plex account, or either one. Only the Plex account that connected Tourtape is accepted, not those of people you share Plex with. Until you choose, that account is the way in.

- **Change it** under Settings, Security. Saving a new method or password signs out every other browser.
- **Connecting Tourtape to another Plex account** makes that account the accepted one, and signs out every other browser.
- **When Plex is down** you can't sign in with Plex, but browsers that are signed in stay so. A password works anyway.
- A sign-in lasts 90 days. After five wrong passwords, a device has to wait before each new attempt, up to 15 minutes.
- Approve a Plex sign-in for Tourtape only if you started it yourself. It lets in the browser that asked.

### Locked out

Run this on the computer that runs Tourtape, with the same `--data` or `TOURTAPE_DATA`, and as the same user. Tourtape can keep running:

```sh
.venv/bin/python -m tourtape reset-sign-in
```

1. It signs out every browser, removes the method and the password, and prints a code. Your artists, the connection and everything else stay.
2. Open Tourtape and sign in with the code. It works once and doesn't need Plex.
3. Choose how to sign in from now on.

If you lose the code, run the command again.

### Names and https

Tourtape answers to IP addresses, names without a dot such as `tower`, and names that end in `.local`, `.lan`, `.home`, `.home.arpa`, `.internal`, `.localdomain`, `.localhost` or `.ts.net`. List any other name in `TOURTAPE_HOSTNAMES`, separated by commas, such as `tourtape.example.com`. This keeps websites from reaching Tourtape through your browser by pointing their own name at its address.

Over plain http, others on the same network could read your password and session, so prefer https (such as `tailscale serve`) where you don't trust the network. Behind a reverse proxy:

- It must pass on the `Host` header as the browser sent it, including the port if there is one. Otherwise every change is refused.
- Cookies are marked `Secure` whenever the browser uses https. This needs no setting.
- If the proxy runs on another computer or in another container, or if Tourtape itself runs in a container, set `FORWARDED_ALLOW_IPS` to the proxy's address as Tourtape sees it. The [guide for Unraid](docs/unraid.md#tailscale-or-a-reverse-proxy) says how to find it. Otherwise all devices share one count of wrong passwords, and one limit of 20 unfinished Plex sign-ins. Never set it to `*`.
- It must set `X-Forwarded-For` to the visitor's address, or append that address to it. If it passes on what the visitor sent, a visitor can avoid the wait after wrong passwords by making up addresses.

## Work on it

```sh
.venv/bin/pip install --require-hashes -r requirements-dev.txt
.venv/bin/pytest
.venv/bin/ruff check && .venv/bin/ruff format --check
```

Pull requests, `main` and `feature/first-version` run the same checks, with the tests dealt out over three jobs, and the [image](#the-image) in another. Tests start the real app as its own process and visit it over HTTP. Only the outside services and the clock are replaced, and a service without a fake gets a dead address.

To look at pages without real services, run `.venv/bin/python -m tests.demo`. It starts the app against the fakes.

To add something, add a file. Pages, migrations and fakes are found by themselves:

- **Page:** a module in `tourtape/pages/` with `routes`, and `sidebar` if it gets an entry there. Its template goes in `tourtape/templates/`, its icon in `templates/icons/`. Styles for that page only go in their own file in `static/`, linked in the `styles` block. Pages are plain functions; use `takes_form` for a submitted form. Every page, picture and static file needs a session by itself; the few exceptions are listed in `tourtape/security.py`, among them the files that the sign-in page loads. Never let a GET change something, because only other methods are protected against requests from other sites.
- **Look:** use the shared styles in `static/style.css` before you write new ones: cards, rows, tables, chips, fields, choices and segments (a row of buttons of which one is chosen). Colours are variables that suit both themes. A page must work at 375 px without scrolling sideways: in a table, put what doesn't fit under the name (`wide` and `narrow-only`). Inline styles are blocked. What the user chooses about the look is in `tourtape/look.py`. A page that belongs to another sidebar entry is listed in that entry's `also`, and in its `parts` if it gets a link of its own below it.
- **A part of a page that is replaced by itself:** give every link and control in it an `id`, so that it keeps the keyboard focus. Answer with `render_part`, which sends nothing if nothing changed. What the user types belongs outside of it, and is sent along with each request (see `artists.html`).
- **Setting:** define it in `tourtape/setting_list.py`, with other words that people may search for, and show it with the `setting` macro of `setting.html` on the tab's template in `templates/settings/`. The macro takes its label from the definition, so the search can't miss it. Show only settings that have an effect. A choice about how playlists are made only has to be added to `CHOICES` in `tourtape/playlist_choices.py` as well: the tab then shows and saves it, and a change asks for a rebuild. Its effect belongs in `Playlists._rebuild`.
- **Connection:** the wizard and Settings share its form (`templates/connections/`) and handler. The address decides which frame the answer gets (`in_setup`).
- **Setup step:** the steps are in `tourtape/setup.py`, and their pages in `tourtape/pages/setup.py`. Next submits the form of the step (`id="step"`), so that nothing entered is dropped; empty fields change nothing. A migration must mark databases that are in use as finished if you change what finished means.
- **Something that pages use**, such as a new connection: create it in `create_app` and add it to `Services`.
- **Migration:** `tourtape/migrations/<ticket, 3 digits>-<what>.sql`. Each file runs once, in the order of the names, in its own transaction. Never edit one that was merged. A single value needs no migration: use `tourtape/settings.py`.
- **Outside service:** get its address from `Runtime.service_url(name, default)` and its timeout from `Runtime.timeout_seconds`.
- **Keys and tokens** are removed from everything that is logged (`tourtape/redaction.py`). For this, make each service's client with `outside.http_client`, and save secrets through `tourtape/settings.py` under a name that ends in `key`, `token`, `password` or `secret`. Log with `logging`, never `print`.
- **Work in the background** with tours and tour playlists, and asking Lidarr which albums it knows, happens in one thread, in `tourtape/checks.py`, so nothing overlaps. Pages only store what is wanted and wake it. Say what a check changed with `results.tell`, in the same transaction as the change.
- **setlist.fm:** ask it only through the one `SetlistFm` in `Services`, which keeps to two requests a second and 1,440 a day. A tour is worked out in `tourtape/tours.py` and nowhere else. To have an artist's shows read again, set `read_at` to NULL in `tracked_artists`, for example in a migration.
- **Solos and jams:** `tourtape/solos.py` recognises them by their title, and rather one too many. They count as songs only while the library has a track with that exact title, which each rebuild looks up. If that changed, the rebuild has the artist's shows read again.
- **Tour playlist:** `tourtape/playlists.py` keeps it, and `tourtape/matching.py` alone chooses the track for a song. To rebuild, call `ask` in a transaction and `go_on` after it. Neither asks setlist.fm. When the user starts it, call `library.ask` in that transaction too, so that artists who arrived a moment ago count.
- **Original artists by name:** `tourtape/originals.py` decides whether a name is enough, and keeps what the user chose. A rebuild looks names up and keeps the candidates with their albums, so that the tour page can show them without asking the media server.
- **Choices of tracks:** `tourtape/song_choices.py` keeps which track the user chose for a song, or that they ignore it. A rebuild puts these on top of what `matching.py` found, and notices better matches. `tourtape/pages/song.py` is one of the few pages that wait for the media server, through `library.ask_now`.
- **Missing songs:** `tourtape/missing.py` alone says which songs are missing: a rebuild looked for them and found nothing. The number in the sidebar asks for itself again after every part of a page that is replaced, so new pages don't have to care.
- **Lidarr:** `tourtape/lidarr.py` talks to it. `tourtape/albums.py` keeps which album it could add for each missing song, and alone sends album requests, after the user confirmed.
- **Media server:** what Plex can do for the rest of the app is listed in `tourtape/media_server/__init__.py`. Every request to the server goes through `Plex._request`, which checks the server before it sends the token. Only `Plex.picture` does that check itself, because a page waits for it.
- **Time:** never use `datetime.now` or `time.sleep`. Use `now()` and `wait_until(moment, wake)` of the runtime's clock. In tests time stands still, and a wait ends when the test calls `clock.advance(...)`. Use `let_time_pass` for a page that waits for setlist.fm.
- **Fake:** a module in `tests/fakes/` with a `FakeService`, its fixture, and `SERVICES`, which maps service names to that fixture. Steps that many tests share are in `tests/steps.py`. After `connect_plex` the browser is signed in, for 90 days on the test's clock; use `sign_in_with_plex` for another browser.

**Dependencies:** edit `requirements.in` or `requirements-dev.in`, then lock them with [pip-tools](https://pypi.org/project/pip-tools/) under Python 3.14:

```sh
for name in requirements requirements-dev; do
  pip-compile --generate-hashes --strip-extras --no-emit-index-url -o $name.txt $name.in
done
```

htmx 2.0.11 is included in `tourtape/static/` under its Zero-Clause BSD licence.

So are two fonts, both from [google/fonts](https://github.com/google/fonts/tree/d50d12f162efc7bde4ce60f64b03949c56c9f317) at commit `d50d12f162ef`. They were only converted to WOFF2, with [fontTools](https://pypi.org/project/fonttools/), so they have all their characters. What they lack comes from the device's own fonts.

- **Figtree** 2.002, for all text: `ofl/figtree/Figtree[wght].ttf`, under the SIL Open Font License 1.1. It has the letters of most European languages in Latin script.
- **Permanent Marker** 1.001, for the setlist sheet: `apache/permanentmarker/PermanentMarker-Regular.ttf`, under the Apache License 2.0. It has few letters beyond those of Western Europe: "ř" or "ě" looks different from the rest of a title.

## The image

`.venv/bin/python licences/collect.py` prints the licences of all that Tourtape reuses. The image is built with it, and the build fails if one is missing. For a new package with compiled code, first look for libraries of others in it, and add their licences to `licences/`. For a new script or font in `static/`, put its licence next to it, like that of htmx. The texts in `licences/` are copies, so compare them when the package that contains the library is updated. For Python itself, a new minor version fails the build until someone looked at it, and the checks compare the notices of each patch release.

Every pull request builds the image, and tests it in containers made as `unraid/tourtape.xml` says. A push to `main` also publishes the tested image as `ghcr.io/sephirothx/tourtape:latest` and `:sha-<commit>`. This repository is public, but that image is private: publishing stops if strangers could download it, because a public image can't be made private again. Security fixes of Python and Debian arrive with the next build.

The tests of the image need Linux with Docker, and OpenSSL 3:

```sh
docker build -t tourtape .
.venv/bin/pytest tests/image --image tourtape
```

They stand in for the internet (`tests/image/internet.py`), so the image needs no option for the fakes. An image must never get one.

## Licence

Tourtape is under the [GNU General Public License, version 3](LICENSE). The software and fonts that it includes keep their own licences.
