# Contributing

Tourtape is a hobby project of one person. For anything bigger than a small fix, please open an [issue](https://github.com/sephirothx/tourtape/issues) first, so that no work is wasted. Report security problems [in private](SECURITY.md).

Read these before you change something:

- [Terms](GLOSSARY.md), used in the code, the issues and the tests
- [Agreed design](docs/design.md)
- [Decisions that are hard to reverse](docs/adr/)

## Set up

You need Python 3.14.

```sh
python3.14 -m venv .venv
.venv/bin/pip install --require-hashes -r requirements-dev.txt
.venv/bin/pytest
.venv/bin/ruff check && .venv/bin/ruff format --check
```

Pull requests and `main` run the same checks, with the tests dealt out over five jobs, and the [image](#the-image) in two more, for x86-64 and ARM. Each test starts the real app as its own process and visits it over HTTP. To save time, `tests/serve.py` loads the app once and starts copies of itself. Only the outside services and the clock are replaced, and a service without a fake gets a dead address.

`main` changes only through pull requests whose `checks` job passed, and release tags (`v*`) can't be moved or deleted.

To look at pages without real services, run `.venv/bin/python -m tests.demo`. It starts the app against the fakes.

**Pictures of the README:** they show the page of a tour. After any change that could alter how it looks, also one to shared styles, the sidebar or a text, draw them again and put them in the same pull request. This needs Google Chrome:

```sh
.venv/bin/python -m tests.readme_pictures
```

If Git shows no change in `docs/pictures/` afterwards, they were still right. The version in them is always the same, so a release doesn't change them. Another computer or version of Chrome can change them slightly, so look before you commit.

## Where things go

To add something, add a file. Pages, migrations and fakes are found by themselves:

- **Page:** a module in `tourtape/pages/` with `routes`, and `sidebar` if it gets an entry there. Its template goes in `tourtape/templates/`, its icon in `templates/icons/`. Styles for that page only go in their own file in `static/`, linked in the `styles` block. Link styles and scripts with `static(name)`, so that browsers load them again after an update. Pages are plain functions; use `takes_form` for a submitted form. Every page, picture and static file needs a session by itself; the few exceptions are listed in `tourtape/security.py`, among them the files that the sign-in page loads. Never let a GET change something, because only other methods are protected against requests from other sites.
- **Look:** use the shared styles in `static/style.css` before you write new ones: cards, rows, tables, chips, fields, choices and segments (a row of buttons of which one is chosen). Colours are variables that suit both themes. A page must work at 375 px without scrolling sideways: in a table, put what doesn't fit under the name (`wide` and `narrow-only`). Inline styles are blocked. What the user chooses about the look is in `tourtape/look.py`. A page that belongs to another sidebar entry is listed in that entry's `also`, and in its `parts` if it gets a link of its own below it.
- **A part of a page that is replaced by itself:** give every link and control in it an `id`, so that it keeps the keyboard focus. Answer with `render_part`, which sends nothing if nothing changed. What the user types belongs outside of it, and is sent along with each request (see `artists.html`).
- **Setting:** define it in `tourtape/setting_list.py`, with other words that people may search for, and show it with the `setting` macro of `setting.html` on the tab's template in `templates/settings/`. The macro takes its label from the definition, so the search can't miss it. Show only settings that have an effect. A choice about how playlists are made only has to be added to `CHOICES` in `tourtape/playlist_choices.py` as well: the tab then shows and saves it, and a change asks for a rebuild. Its effect belongs in `Playlists._rebuild`.
- **Connection:** the wizard and Settings share its form (`templates/connections/`) and handler. The address decides which frame the answer gets (`in_setup`).
- **Setup step:** the steps are in `tourtape/setup.py`, and their pages in `tourtape/pages/setup.py`. Next submits the form of the step (`id="step"`), so that nothing entered is dropped; empty fields change nothing. A migration must mark databases that are in use as finished if you change what finished means.
- **Something that pages use**, such as a new connection: create it in `create_app` and add it to `Services`.
- **Migration:** `tourtape/migrations/<ticket, 3 digits>-<what>.sql`. Each file runs once, in the order of the names, in its own transaction. Never edit one that was merged. A single value needs no migration: use `tourtape/settings.py`.
- **Outside service:** get its address from `Runtime.service_url(name, default)` and its timeout from `Runtime.timeout_seconds`.
- **Keys and tokens** are removed from everything that is logged (`tourtape/redaction.py`). For this, make each service's client with `outside.http_client`, and save secrets through `tourtape/settings.py` under a name that ends in `key`, `token`, `password` or `secret`. Log with `logging`, never `print`.
- **Work in the background** with tours and tour playlists, and asking Lidarr and MusicBrainz which albums they know, happens in one thread, in `tourtape/checks.py`, so nothing overlaps. Pages only store what is wanted and wake it. Say what changed with `results.tell`, in the same transaction as the change: it goes to the running check, or else becomes an entry of its own.
- **Activity:** `tourtape/entries.py` keeps what happened outside of a check. When a page changes something about an artist or a song, call `entries.by_user` in the same transaction. For a changed setting call `log_changed` instead, which only notes its name in the log.
- **setlist.fm:** ask it only through the one `SetlistFm` in `Services`, which keeps to two requests a second and 1,440 a day. A tour is worked out in `tourtape/tours.py` and nowhere else. To have an artist's shows read again, set `read_at` to NULL in `tracked_artists`, for example in a migration.
- **Solos and jams:** `tourtape/solos.py` recognises them by their title, and rather one too many. They count as songs only while the library has a track with that exact title, which each rebuild looks up. If that changed, the rebuild has the artist's shows read again.
- **Tour playlist:** `tourtape/playlists.py` keeps it, and `tourtape/matching.py` alone chooses the track for a song. To rebuild, call `ask` in a transaction and `go_on` after it. Neither asks setlist.fm. When the user starts it, call `library.ask` in that transaction too, so that artists who arrived a moment ago count.
- **Original artists by name:** `tourtape/originals.py` decides whether a name is enough, and keeps what the user chose. A rebuild looks names up and keeps the candidates with their albums, so that the tour page can show them without asking the media server.
- **Choices of tracks:** `tourtape/song_choices.py` keeps which track the user chose for a song, or that they ignore it. A rebuild puts these on top of what `matching.py` found, and notices better matches. `tourtape/pages/song.py` is one of the few pages that wait for the media server, through `library.ask_now`.
- **Statistics of a tour:** `tourtape/tour_statistics.py` counts them and says which album a song counts for. That isn't its match: it doesn't change with the user's settings. Each rebuild saves it in `song_albums`.
- **Missing songs:** `tourtape/missing.py` alone says which songs are missing: a rebuild looked for them and found nothing. The number in the sidebar asks for itself again after every part of a page that is replaced, so new pages don't have to care.
- **Lidarr:** `tourtape/lidarr.py` talks to it. `tourtape/albums.py` keeps which album it could add for each missing song, and alone sends album requests, after the user confirmed. `tourtape/album_searches.py` then has Lidarr search, and finds out whether it did. `tourtape/album_arrivals.py` notices when the album is in the media server, and asks for a rebuild. The fake shows what Lidarr leaves undone, so don't make it kinder.
- **MusicBrainz:** `tourtape/musicbrainz.py` finds albums for songs that Lidarr lists no album for, with at most one request a second. Only `tourtape/albums.py` uses it, and only while Lidarr is set to Ask.
- **Media server:** what Plex can do for the rest of the app is listed in `tourtape/media_server/__init__.py`. Every request to the server goes through `Plex._request`, which checks the server before it sends the token. Only `Plex.picture` does that check itself, because a page waits for it.
- **New versions:** `tourtape/releases.py` asks GitHub for the newest release, and only if the user turned that on. It also knows which version this is. An image learns its commit, and the number of changes since the last release, when the workflow builds it.
- **Time:** never use `datetime.now` or `time.sleep`. Use `now()` and `wait_until(moment, wake)` of the runtime's clock. In tests time stands still, and a wait ends when the test calls `clock.advance(...)`. After that, `clock.app_is_done(...)` waits until the thread of `tourtape/checks.py` has done all that is due, so never sleep for that. Use `let_time_pass` for a page that waits for setlist.fm.
- **Fake:** a module in `tests/fakes/` with a `FakeService`, its fixture, and `SERVICES`, which maps service names to that fixture. Steps that many tests share are in `tests/steps.py`. After `connect_plex` the browser is signed in, for 90 days on the test's clock; use `sign_in_with_plex` for another browser.

## Dependencies

Edit `requirements.in` or `requirements-dev.in`, then lock them with [pip-tools](https://pypi.org/project/pip-tools/) under Python 3.14:

```sh
for name in requirements requirements-dev; do
  pip-compile --generate-hashes --strip-extras --no-emit-index-url -o $name.txt $name.in
done
```

### Credits

htmx 2.0.11 is included in `tourtape/static/` under its Zero-Clause BSD licence.

So are two fonts, both from [google/fonts](https://github.com/google/fonts/tree/d50d12f162efc7bde4ce60f64b03949c56c9f317) at commit `d50d12f162ef`. They were only converted to WOFF2, with [fontTools](https://pypi.org/project/fonttools/), so they have all their characters. What they lack comes from the device's own fonts.

- **Figtree** 2.002, for all text: `ofl/figtree/Figtree[wght].ttf`, under the SIL Open Font License 1.1. It has the letters of most European languages in Latin script.
- **Permanent Marker** 1.001, for the setlist sheet: `apache/permanentmarker/PermanentMarker-Regular.ttf`, under the Apache License 2.0. It has few letters beyond those of Western Europe: "ř" or "ě" looks different from the rest of a title.

The pictures of the README show a photo, `artwork/linkin-park.jpg`: [From Zero Lead Press Photo](https://commons.wikimedia.org/wiki/File:Linkin_Park_-_From_Zero_Lead_Press_Photo_-_James_Minchin_III.jpg) by James Minchin III, made smaller and cropped, under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). So the pictures in `docs/pictures/` are under that licence too, and the README has to keep its link to these credits. Neither is in the image.

## The image

`.venv/bin/python licences/collect.py` prints the licences of all that Tourtape reuses. The image is built with it, and the build fails if one is missing. For a new package with compiled code, first look for libraries of others in it, in its versions for x86-64 and for ARM, and add their licences to `licences/`. For a new script or font in `static/`, put its licence next to it, like that of htmx. The texts in `licences/` are copies, so compare them when the package that contains the library is updated. For Python itself, a new minor version fails the build until someone looked at it, and the checks compare the notices of each patch release.

Every pull request builds the image on x86-64 and on 64-bit ARM, and tests each in containers made as `unraid/tourtape.xml` says. If one of them fails, nothing can be merged. A push to `main` also publishes the two tested images as `ghcr.io/sephirothx/tourtape:sha-<commit>-amd64` and `-arm64`, and puts them together under the names for users: `:edge` and `:sha-<commit>`, and `:latest` if it is a [release](#releases). Security fixes of Python and Debian arrive with the next build, so users of `latest` get them with the next release.

The tests of the image need Linux with Docker, and OpenSSL 3:

```sh
docker build -t tourtape .
.venv/bin/pytest tests/image --image tourtape
```

They stand in for the internet (`tests/image/internet.py`), so the image needs no option for the fakes. An image must never get one.

## Releases

**With every change that users notice**, add a line to `CHANGELOG.md` in the same pull request, under `## Unreleased` at the top. Add that section if it isn't there. Write it for users: what is new, and what they have to do when they update. Leave out what only matters in the code.

**Merging a new number makes a release.** It gets a pull request of its own, with nothing else in it:

1. In `CHANGELOG.md`, rename `## Unreleased` to the new number, such as `## 0.2.0`.
2. Raise `__version__` in `tourtape/__init__.py` to the same number: the last part for fixes, the middle one for new features, or if users have to do something when they update. A test compares the two.

When the checks have passed on `main`, the tested images are also published under its number and as `latest`. The workflow also makes the tag (`v0.1.0`) and the release on GitHub, with that section as its notes. It does so whenever the number has no tag yet. Never delete the tag of a release: the next merge would publish that number again.

- **If publishing fails halfway**, run the failed jobs again. After a day the tested images are gone, so run all jobs then.
- **If several pull requests are merged quickly**, one in the middle can go without an image. A release among them is then made from the next commit.
- **Never run a workflow run from before 0.1.0 again.** It would still publish its old image as `latest`.
