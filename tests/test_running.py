import contextlib
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event

import httpx2
import pytest
import uvicorn

from tests.harness import ROOT
from tests.steps import artist_names, check_now, connect_plex, marks, sign_in_with_plex
from tourtape.runtime import SystemClock
from tourtape.server import serve


def test_the_end_of_a_page_is_sent_at_once(monkeypatch):
    # Only Linux shows the 40 ms that it takes otherwise, so this looks at the connection.
    monkeypatch.setattr(uvicorn.Server, "run", lambda self, sockets: None)
    with socket.create_server(("127.0.0.1", 0)) as listener:
        serve(None, listener)
        with socket.create_connection(listener.getsockname()), listener.accept()[0] as connection:
            assert connection.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY)


def test_a_long_wait_ends_when_the_clock_is_set_back():
    class SetBack(SystemClock):
        days = 5

        def now(self):
            return datetime(2026, 7, 1, tzinfo=UTC) + timedelta(days=self.days)

    clock, looks = SetBack(), []

    class Wake(Event):
        def wait(self, timeout=None):
            looks.append(timeout)
            clock.days = 0
            return len(looks) > 1  # Or this would never end.

    clock.wait_until(clock.now() + timedelta(hours=1), Wake())

    assert len(looks) == 1


def test_the_documented_command_starts_the_app_and_keeps_its_data_in_one_folder(tmp_path):
    process = subprocess.Popen(
        [sys.executable, "-m", "tourtape", "--data", "my-data", "--port", "0"],
        cwd=tmp_path,
        env={
            "PATH": os.environ["PATH"],
            "PYTHONPATH": str(ROOT),
            "PYTHONDONTWRITEBYTECODE": "1",
            "TOURTAPE_HOSTNAMES": "music.example.com, tour.example.com",
        },
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    try:
        url = re.search(r"http://\S+", process.stdout.readline())[0]
        page = httpx2.get(url, follow_redirects=True, timeout=10, trust_env=False)
        answers = [
            httpx2.get(url, headers={"Host": name}, trust_env=False).status_code
            for name in ("music.example.com", "tour.example.com", "other.example.com")
        ]
    finally:
        process.terminate()
        process.wait()
        process.stdout.close()

    assert "Welcome to Tourtape" in page.text
    assert answers == [303, 303, 421]
    assert [path.name for path in tmp_path.iterdir()] == ["my-data"]


def test_an_upgrade_keeps_the_data_and_runs_migrations_of_parallel_branches(
    browser, tourtape, plex_tv, plex, tmp_path
):
    for name in ("Band A", "Band B", "Band C"):
        plex.add_artist(name)
    connect_plex(browser, plex_tv)
    migrations = Path(shutil.copytree(ROOT / "tourtape/migrations", tmp_path / "migrations"))
    rename = (
        "CREATE TABLE {0} (id TEXT); UPDATE library_artists SET name = '{0}' WHERE name = '{1}'"
    )

    # One branch was merged and released first, and the other one's file sorts before it.
    (migrations / "902-late.sql").write_text(rename.format("late", "Band B"))
    tourtape.migrations_dir = migrations
    tourtape.restart()
    assert artist_names(browser.open("/artists")) == ["Band A", "late", "Band C"]

    (migrations / "901-early.sql").write_text(rename.format("early", "Band A"))
    tourtape.restart()
    assert artist_names(browser.open("/artists")) == ["early", "late", "Band C"]

    tourtape.restart()  # Nothing runs twice.
    assert artist_names(browser.open("/artists")) == ["early", "late", "Band C"]


def test_data_of_an_early_version_still_works(
    browser, tourtape, plex_tv, plex, setlistfm, tmp_path
):
    """The data was made by the version that first created playlists (#18), before most
    migrations, against these same fakes. It isn't to be updated."""
    band = plex.add_artist("Sample Band")
    track = plex.add_track(band, "One")
    track.key = "18"
    plex.add_artist("Quiet Duo")
    setlistfm.add_show(band, "2026-06-01", ["One", "Two"])
    playlist = plex.add_playlist("Sample Band – Sample Tour (2026)", [track], key="20")
    playlist.guid = "com.plexapp.agents.none://made-up-sample-machine-1-5002"
    early = tmp_path / "early.db"
    data = (ROOT / "tests/early-data.sql").read_text(encoding="utf-8")
    with contextlib.closing(sqlite3.connect(early)) as conn:
        conn.executescript(data.replace("PLEX-ADDRESS", f"{plex.host}:{plex.port}"))

    tourtape.replace_data(early)
    sign_in_with_plex(browser, plex_tv)
    page = browser.open("/")

    assert page.path == "/artists"
    switches = {s.get_text(strip=True): s["aria-checked"] for s in page.all("[role=switch]")}
    assert switches == {"Track Quiet Duo": "false", "Track Sample Band": "true"}
    assert "Failed" not in check_now(browser).one(".check").text
    page = browser.open(f"/artists/{band.mbid}")
    assert marks(page) == {"One": "In your library", "Two": "Missing"}
    assert [(p.key, p.songs) for p in plex.playlists] == [("20", ["One"])]


def run(folder: Path, *options: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "tourtape", *options, "--data", str(folder), "--port", "0"],
        cwd=ROOT,
        env={"PATH": os.environ["PATH"]},
        capture_output=True,
        text=True,
        timeout=10,
    )


@pytest.mark.parametrize("command", ["start", "reset-sign-in"])
@pytest.mark.parametrize("closed", ["the folder", "a file in it"])
def test_a_folder_it_may_not_write_to_is_explained(tmp_path, command, closed):
    folder = tmp_path / "my-data"
    folder.mkdir()
    database = folder / "tourtape.db"
    database.touch()
    (folder if closed == "the folder" else database).chmod(0o500)
    try:
        result = run(folder, command)
    finally:
        folder.chmod(0o700)

    assert result.returncode == 1
    assert "Traceback" not in result.stderr
    for part in (f"can't write to {folder}", f"user {os.getuid()} and group {os.getgid()}"):
        assert part in result.stderr


def test_a_file_that_vanishes_meanwhile_is_no_problem(tmp_path, browser, tourtape, plex_tv, plex):
    """As the -wal file does when the running app closes the database. A link to nothing looks
    the same: it is listed, but isn't there."""
    connect_plex(browser, plex_tv)
    (tourtape.data_dir / "vanished").symlink_to(tmp_path / "nothing")

    result = run(tourtape.data_dir, "reset-sign-in")

    assert "can't write" not in result.stderr
    assert "sign in with this code" in result.stdout


def test_a_folder_that_cannot_be_made_is_explained(tmp_path):
    tmp_path.chmod(0o500)
    try:
        result = run(tmp_path / "my-data")
    finally:
        tmp_path.chmod(0o700)

    assert result.returncode == 1
    assert f"can't write to {tmp_path / 'my-data'}" in result.stderr


def test_listening_at_every_address_does_not_print_one_that_leads_nowhere(tmp_path):
    process = subprocess.Popen(
        [sys.executable, "-m", "tourtape", "--data", str(tmp_path), "--port", "0"],
        cwd=ROOT,
        env={"PATH": os.environ["PATH"], "TOURTAPE_HOST": "0.0.0.0"},
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    try:
        line = process.stdout.readline()
    finally:
        process.terminate()
        process.wait()
        process.stdout.close()

    assert re.fullmatch(r"Tourtape listens at every address, on port \d+\n", line)
