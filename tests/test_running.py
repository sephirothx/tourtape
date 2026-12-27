import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import httpx2

from tests.harness import ROOT
from tests.steps import artist_names, connect_plex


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

    assert "Connect your media server" in page.text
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
