# Tourtape

A self-hosted web app that follows the tours of artists in your music library and keeps one playlist per tour up to date, for listening in Plexamp.

**Status:** the first version is being built. So far you can connect Plex, enter a setlist.fm key, and track artists to see the typical set of their latest tour.

- [Terms](GLOSSARY.md)
- [Agreed design](docs/design.md)
- [Decisions that are hard to reverse](docs/adr/)

Setlist data comes from [setlist.fm](https://www.setlist.fm/).

## Run it

You need Python 3.14. Once:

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

**Tourtape has no sign-in yet, so keep it on this computer.** Anyone who can open its pages can see your artists, change the connections, and get hold of your Plex token by pointing Tourtape at a server of their own.

All data is in the one data folder: `tourtape.db` (settings, artists, tours, the Plex token and the setlist.fm key, so keep it private) and `pictures/` (copies that Tourtape fetches again when they are gone).

## Work on it

```sh
.venv/bin/pip install --require-hashes -r requirements-dev.txt
.venv/bin/pytest
.venv/bin/ruff check && .venv/bin/ruff format --check
```

Pull requests, `main` and `feature/first-version` run the same checks. Tests start the real app as its own process and visit it over HTTP. Only the outside services and the clock are replaced, and a service without a fake gets a dead address.

To look at pages without real services, run `.venv/bin/python -m tests.demo`. It starts the app against the fakes.

To add something, add a file. Pages, migrations and fakes are found by themselves:

- **Page:** a module in `tourtape/pages/` with `routes`, and `sidebar` if it gets an entry there. Its template goes in `tourtape/templates/`, its icon in `templates/icons/`. Styles for that page only go in their own file in `static/`, linked in the `styles` block. Pages are plain functions; use `takes_form` for a submitted form. Never let a GET change something, because only other methods are protected against requests from other sites.
- **Something that pages use**, such as a new connection: create it in `create_app` and add it to `Services`.
- **Migration:** `tourtape/migrations/<ticket, 3 digits>-<what>.sql`. Each file runs once, in the order of the names, in its own transaction. Never edit one that was merged. A single value needs no migration: use `tourtape/settings.py`.
- **Outside service:** get its address from `Runtime.service_url(name, default)` and its timeout from `Runtime.timeout_seconds`.
- **setlist.fm:** ask it only through the one `SetlistFm` in `Services`, which keeps to two requests a second and 1,440 a day. A tour is worked out in `tourtape/tours.py` and nowhere else. To have an artist's shows read again, set `read_at` to NULL in `tracked_artists`, for example in a migration.
- **Time:** never use `datetime.now` or `time.sleep`. Use `now()` and `wait_until(moment, wake)` of the runtime's clock. In tests time stands still, and a wait ends when the test calls `clock.advance(...)`. Use `let_time_pass` for a page that waits for setlist.fm.
- **Fake:** a module in `tests/fakes/` with a `FakeService`, its fixture, and `SERVICES`, which maps service names to that fixture. Steps that many tests share are in `tests/steps.py`.

**Dependencies:** edit `requirements.in` or `requirements-dev.in`, then lock them with [pip-tools](https://pypi.org/project/pip-tools/) under Python 3.14:

```sh
for name in requirements requirements-dev; do
  pip-compile --generate-hashes --strip-extras --no-emit-index-url -o $name.txt $name.in
done
```

htmx 2.0.11 is included in `tourtape/static/` under its Zero-Clause BSD licence.
