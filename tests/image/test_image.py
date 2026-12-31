"""What only the finished image can show. Everything else is tested without it."""

import os
import re
import shlex
import subprocess
import time

import pytest

from tests.fakes.base import FakeService
from tests.harness import ROOT
from tests.image.container import docker
from tests.steps import (
    CONNECTIONS,
    artist_names,
    built_page,
    check_now,
    connect_plex,
    enter_key,
    finish_setup,
    sign_in_with_password,
    track,
)

# The same tests as for the app alone, here in a container of the image.
from tests.test_running import test_data_of_an_early_version_still_works  # noqa: F401
from tests.test_setup import (  # noqa: F401
    test_a_new_user_goes_from_the_first_visit_to_the_first_playlist,
)

PASSWORD = "a made-up password"


@pytest.fixture
def newer_image(image):
    """As the next version could be: other code, and a migration more."""
    name = f"{image}-newer"
    recipe = f"""
        FROM {image}
        USER 0
        RUN echo "UPDATE library_artists SET name = 'Newer Band';" \\
            > tourtape/migrations/999-newer.sql
        USER 99:100
    """
    subprocess.run(["docker", "build", "-q", "-t", name, "-"], input=recipe, text=True, check=True)
    yield name
    docker("rmi", "--force", name)


def test_a_newer_image_keeps_settings_tracked_artists_and_playlists(
    browser, tourtape, new_container, newer_image, plex_tv, plex, setlistfm, band
):
    connect_plex(browser, plex_tv)
    enter_key(browser)
    finish_setup(browser, "password", PASSWORD)
    track(browser, band)
    built_page(browser, band)
    [playlist] = plex.playlists
    tourtape.remove()

    updated = new_container(image=newer_image)
    updated.start()
    browser.app = updated

    page = browser.open("/artists")  # Still signed in.
    assert (page.path, artist_names(page)) == ("/artists", ["Newer Band"])  # Its migration ran.
    assert page.one("[role=switch]")["aria-checked"] == "true"
    assert "it is saved" in browser.open(CONNECTIONS).text
    browser.http.cookies.clear()
    assert browser.open("/artists").path == "/sign-in"
    assert sign_in_with_password(browser, PASSWORD).path == "/artists"
    plex.add_track(band, "Two")
    setlistfm.add_show(band, "2026-06-02", ["One", "Two"])
    assert "Failed" not in check_now(browser).one(".check").text
    assert plex.playlists == [playlist]
    assert playlist.songs == ["One", "Two"]


def test_it_runs_without_root_and_writes_only_to_its_folder(
    new_container, new_browser, plex_tv, plex, band
):
    # Without the protection of the template, which would stop it from writing elsewhere.
    container = new_container(hardened=False)
    container.start()
    browser = new_browser()
    browser.app = container
    connect_plex(browser, plex_tv)
    enter_key(browser)
    track(browser, band)
    built_page(browser, band)
    browser.open(browser.open("/artists").one(".card img")["src"])

    status = container.run("cat", "/proc/1/status")
    assert re.search(r"^Uid:\s+99\s+99\s+99\s+99$", status, re.M)
    assert re.search(r"^Gid:\s+100\s+100\s+100\s+100$", status, re.M)
    # Docker itself made the place for the file that is mounted by the tests.
    assert docker("diff", container.id) == "A /authority.pem"
    names = {name.split("/")[0] for name, _ in map(str.split, container.files()[1:])}
    assert {"tourtape.db", "pictures"} <= names
    assert {owner for _, owner in map(str.split, container.files()[1:])} == {"99:100"}


def test_any_user_can_run_it(new_container):
    container = new_container("--user", "4321:1234", owner="4321:1234")
    container.start()
    assert "tourtape.db 4321:1234" in container.files()


def test_a_folder_of_another_user_is_explained(new_container):
    container = new_container(owner="0:0")
    docker("start", container.id)
    assert docker("wait", container.id) == "1"
    assert "can't write to /data" in container.log
    assert "user 99 and group 100" in container.log
    assert "Traceback" not in container.log


def test_it_stops_when_asked(tourtape, browser):
    browser.open("/")
    started = time.monotonic()
    tourtape.stop()
    assert time.monotonic() - started < 8  # After 10 seconds, Docker would end it by force.
    assert tourtape.inspect("{{.State.ExitCode}}") == "0"
    assert "Finished server process" in tourtape.log


def test_sign_in_is_reset_in_the_console(tourtape, browser, plex_tv, plex, band):
    connect_plex(browser, plex_tv)
    finish_setup(browser, "password", PASSWORD)

    told = tourtape.run("python", "-m", "tourtape", "reset-sign-in")

    code = re.search(r"code: (\S+)", told)[1]
    page = browser.open("/")
    assert page.path == "/sign-in"
    assert browser.submit(page, "Sign in with the code", code=code).path != "/sign-in"
    assert artist_names(browser.open("/artists")) == ["Sample Band"]


def test_the_time_is_that_of_the_server(new_container, new_browser, plex_tv, plex):
    container = new_container("-e", "TZ=Pacific/Kiritimati")  # Unraid passes its own.
    container.start()
    browser = new_browser()
    browser.app = container
    connect_plex(browser, plex_tv)
    assert "Pacific/Kiritimati" in browser.open("/settings/schedule").text
    there = container.run("date", "+%Y-%m-%d %H:%M %Z")
    assert there.endswith("+14")
    assert there[:10] in container.log


def test_it_knows_what_it_was_built_from(tourtape, browser, plex_tv, plex):
    commit = tourtape.inspect('{{index .Config.Labels "org.opencontainers.image.revision"}}')
    assert tourtape.run("printenv", "TOURTAPE_COMMIT") == commit
    changes = tourtape.run("printenv", "TOURTAPE_CHANGES")
    assert changes == os.environ.get("CHANGES", "")  # The workflow counted them.
    changes = int(changes or 0)
    connect_plex(browser, plex_tv)
    page = browser.open("/settings/about")
    assert (f"commit {commit[:7]}" if commit else "Tourtape") in page.one("#installed").get_text()
    assert len(page.all(".sidebar .edge")) == (changes > 0)
    version = page.one(".sidebar .version").get_text()
    assert (f"+{changes} " in version) == (changes > 0)


def test_only_what_the_app_needs_is_in_the_image(tourtape):
    app = tourtape.run("ls", "/app").split()
    assert app == ["LICENCES.txt", "LICENSE", "tourtape"]
    installed = tourtape.run("python", "-m", "pip", "list", "--format=freeze").lower()
    needed = re.findall(r"^[\w-]+==\S+", (ROOT / "requirements.txt").read_text(), re.M)
    extra = {line.replace("_", "-") for line in installed.splitlines()} - set(needed)
    assert [line.partition("==")[0] for line in extra] == ["pip"]


def test_every_library_in_the_image_has_its_licence(tourtape):
    licences = tourtape.run("cat", "/app/LICENCES.txt").lower()
    installed = tourtape.run("python", "-m", "pip", "list", "--format=freeze").lower()
    for line in installed.splitlines():
        assert f"\n{line.replace('_', '-').replace('==', ' ')}\n" in licences
    # pip brings libraries of its own.
    inside_pip = "from pathlib import Path; import pip._vendor as inside; "
    inside_pip += "print(*(p.parent.name for p in Path(inside.__path__[0]).glob('*/__init__.py')))"
    inside = tourtape.run("python", "-c", inside_pip).lower().split()
    assert len(inside) > 5
    assert [name for name in inside if f"_vendor/{name}/" not in licences] == []
    packages = tourtape.run("dpkg-query", "-W", "-f", "${Package}\n").split()
    documented = tourtape.run("sh", "-c", "ls /usr/share/doc/*/copyright")
    assert packages
    assert [p for p in packages if f"/usr/share/doc/{p}/copyright" not in documented] == []


def test_fonts_are_served_as_fonts(tourtape, browser):
    """Python also asks the system which type a file has, so this can differ in the image."""
    css = browser.open("/static/style.css").response.text
    font = browser.open(re.search(r"/static/[\w.-]+\.woff2", css)[0]).response
    assert (font.status_code, font.headers["content-type"]) == (200, "font/woff2")
    licences = tourtape.run("cat", "/app/LICENCES.txt")
    assert "\nfigtree 2.002\n" in licences
    assert "\npermanent-marker 1.001\n" in licences


def test_a_program_on_the_host_counts_as_the_gateway(tourtape, browser):
    """The guide names this address for a proxy on the host."""
    browser.open("/")
    assert f"uvicorn.access: {FakeService.host}:" in tourtape.log


def test_it_trusts_the_usual_certificates(tourtape):
    """The other tests bring their own authority, so they wouldn't notice."""
    count = "import ssl; print(ssl.create_default_context().cert_store_stats()['x509_ca'])"
    assert int(tourtape.run("env", "-u", "SSL_CERT_FILE", "python", "-c", count)) > 50


def test_the_command_of_the_guide_runs_it(image):
    guide = (ROOT / "docs" / "getting-started.md").read_text()
    command = re.search(
        r"^docker (run .+?) +\\?\s*ghcr\.io/sephirothx/tourtape:latest$", guide, re.M | re.S
    )
    # Names and a port of its own, so that it never touches a Tourtape that is in use here.
    name = "tourtape-guide-test"
    options = command[1].replace("\\\n", " ").replace("--name tourtape", f"--name {name}")
    options = options.replace("-v tourtape:", f"-v {name}:").replace("-p 8788:", "-p 127.0.0.1::")
    assert options.count(name) == 2
    try:
        docker(*shlex.split(options), image)
        deadline = time.monotonic() + 30
        while (health := docker("inspect", "-f", "{{.State.Health.Status}}", name)) != "healthy":
            assert time.monotonic() < deadline, f"The container is {health}"
            time.sleep(0.1)
        docker("exec", name, "test", "-f", "/data/tourtape.db")
    finally:
        subprocess.run(["docker", "rm", "--force", name], capture_output=True)
        subprocess.run(["docker", "volume", "rm", "--force", name], capture_output=True)
