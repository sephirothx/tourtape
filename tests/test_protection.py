import socket

import pytest

from tests.steps import SETUP, connect_plex, finish_setup, sign_in_with_password


@pytest.mark.parametrize(
    "headers", [{}, {"Origin": "null"}, {"Origin": "http://elsewhere.example"}]
)
def test_a_change_asked_for_by_another_site_is_refused(browser, tourtape, plex_tv, headers):
    response = browser.http.post(f"{tourtape.url}{SETUP}/sign-in", headers=headers)

    assert response.status_code == 403
    assert plex_tv.requests == []


@pytest.mark.parametrize("path", ["/sign-in", "/sign-in/media-server", "/settings/security"])
def test_another_site_cannot_change_how_the_user_signs_in(browser, tourtape, plex_tv, plex, path):
    connect_plex(browser, plex_tv)

    response = browser.http.post(
        tourtape.url + path,
        data={"method": "password", "password": "their password", "again": "their password"},
        headers={"Origin": "http://elsewhere.example"},
    )

    assert response.status_code == 403
    assert "Sign in with Plex" in browser.submit(browser.open("/artists"), "Sign out").text


@pytest.mark.parametrize(
    ("host", "status"),
    [
        ("tower:8788", 200),
        ("Tower.local", 200),
        ("tower.lan:8788", 200),
        ("tower.sample-net.ts.net", 200),
        ("192.0.2.10:8788", 200),
        ("[2001:db8::1]:8788", 200),
        ("music.example.com", 200),  # Given at the start.
        ("elsewhere.example:8788", 421),
        ("192.0.2.10.elsewhere.example", 421),
        ("ts.net.elsewhere.example", 421),
        ("example.com", 421),
        ("[nonsense", 421),
        ("", 421),
    ],
)
def test_only_names_of_a_home_network_or_from_the_start_are_answered(
    browser, tourtape, plex_tv, host, status
):
    """A site could otherwise give its own name Tourtape's address, and pass as Tourtape."""
    tourtape.host_names = ["music.example.com"]
    tourtape.restart()

    page = browser.http.get(f"{tourtape.url}{SETUP}", headers={"Host": host})
    action = browser.http.post(
        f"{tourtape.url}{SETUP}/sign-in", headers={"Host": host, "Origin": f"http://{host}"}
    )

    assert page.status_code == status
    assert action.status_code == (303 if status == 200 else 421)
    assert len(plex_tv.requests) == (1 if status == 200 else 0)


def test_an_origin_that_cannot_be_read_is_another_site(browser, tourtape, plex_tv):
    page = browser.http.get(f"{tourtape.url}{SETUP}", headers={"Origin": "http://["})
    action = browser.http.post(f"{tourtape.url}{SETUP}/sign-in", headers={"Origin": "http://["})

    assert page.status_code == 200
    assert action.status_code == 403
    assert plex_tv.requests == []


@pytest.mark.parametrize("length_known", [True, False])
def test_a_form_that_is_far_too_long_is_refused(browser, tourtape, plex_tv, plex, length_known):
    """The sign-in page is open to everyone, and a form is kept in memory."""
    part = b"password=" + b"x" * 100_000 + b"&"
    headers = {"Origin": tourtape.url, "Content-Type": "application/x-www-form-urlencoded"}

    def send(parts: int) -> int:
        content = part * parts if length_known else (part for _ in range(parts))
        url = f"{tourtape.url}/sign-in"
        return browser.http.post(url, content=content, headers=headers).status_code

    connect_plex(browser, plex_tv)
    assert send(5) != 413  # Such as to ignore thousands of songs at once.
    assert send(30) == 413


def test_a_form_that_arrives_only_in_part_does_nothing(
    browser, new_browser, tourtape, plex_tv, plex
):
    connect_plex(browser, plex_tv)
    finish_setup(browser, "password", "a made-up password")
    host = tourtape.url.removeprefix("http://")
    head = (
        f"POST /sign-in HTTP/1.1\r\nHost: {host}\r\nOrigin: {tourtape.url}\r\n"
        "Content-Type: application/x-www-form-urlencoded\r\nContent-Length: 90\r\n\r\n"
    )

    for _ in range(6):  # As many wrong passwords would mean a wait.
        with socket.create_connection(host.split(":")) as connection:
            connection.sendall(f"{head}password=a made".encode())
            connection.shutdown(socket.SHUT_WR)
            assert connection.recv(1000) == b""

    assert sign_in_with_password(new_browser(), "a made-up password").path == "/artists"
