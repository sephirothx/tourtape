"""Connecting Lidarr, and choosing whether Tourtape may ask it for albums."""

import ssl
import subprocess
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest

from tests.fakes.base import Response
from tests.fakes.lidarr import KEY
from tests.steps import (
    CONNECTIONS,
    LIDARR_MODE,
    choose_method,
    connect_lidarr,
    connect_plex,
    sign_in_with_password,
)


@pytest.fixture(autouse=True)
def signed_in(browser, plex_tv, plex):
    connect_plex(browser, plex_tv)


def mode(browser) -> str:
    return browser.open(LIDARR_MODE).one("[name=mode][checked]")["value"]


def lidarr_part(page) -> str:
    """What Settings says about Lidarr."""
    return " ".join(page.one("#lidarr").get_text(" ").split())


def test_lidarr_is_connected_and_set_to_ask(browser, tourtape, lidarr):
    assert "Connected" not in lidarr_part(browser.open(CONNECTIONS))
    assert browser.open(LIDARR_MODE).all("[name=mode]") == []  # Nothing to choose yet.

    page = connect_lidarr(browser, lidarr)

    assert "Connected" in lidarr_part(page)
    assert mode(browser) == "ask"

    browser.submit(browser.open(LIDARR_MODE), "Save", mode="off")
    tourtape.restart()
    page = browser.open(CONNECTIONS)
    assert (mode(browser), "Connected" in lidarr_part(page)) == ("off", True)
    # Testing the connection again doesn't turn it on.
    page = browser.submit(page, "Test and save Lidarr")
    assert "just now" in lidarr_part(page)
    assert mode(browser) == "off"


def test_the_address_can_have_a_url_base(browser, lidarr):
    lidarr.base = "/lidarr"

    page = connect_lidarr(browser, lidarr, f" {lidarr.address}/ ")

    assert "Connected" in lidarr_part(page)
    assert page.one("[name=address]")["value"] == lidarr.address


@pytest.mark.parametrize(
    ("trouble", "says"),
    [
        ("wrong key", "refused this key"),
        ("another app", "isn't Lidarr"),
        ("a website", "isn't Lidarr"),
        ("down", "can't reach Lidarr"),
        ("error", "error 500"),
    ],
)
def test_a_connection_that_does_not_work_is_not_saved(browser, lidarr, trouble, says):
    if trouble == "wrong key":
        lidarr.key = "another-key"
    elif trouble == "another app":
        lidarr.app_name = "Radarr"
    elif trouble == "a website":
        lidarr.errors["GET /system"] = Response(200, b"<p>Hello</p>", "text/html")
    elif trouble == "down":
        lidarr.outage = "down"
    else:
        lidarr.errors["GET /system"] = Response(500)

    page = connect_lidarr(browser, lidarr)

    assert says in page.one(".problem").get_text()
    assert page.one("[name=address]")["value"] == lidarr.address  # To correct it.
    assert "Connected" not in lidarr_part(browser.open(CONNECTIONS))


def test_a_mistyped_name_gets_an_answer(browser):
    page = connect_lidarr(browser, None, address="http://tower..lan:8686")

    assert page.status == 422
    assert "can't reach Lidarr" in lidarr_part(page)


def test_a_redirect_is_not_followed(browser, lidarr, other_lidarr):
    lidarr.base = "/lidarr"
    lidarr.redirects_to = other_lidarr.url

    page = connect_lidarr(browser, lidarr, lidarr.url)

    assert "URL base" in page.one(".problem").get_text()
    assert other_lidarr.requests == []


@pytest.mark.parametrize(
    ("address", "key"),
    [
        ("", KEY),
        ("ftp://tower", KEY),
        ("http://user:word@tower", KEY),
        ("http://tower/?a=b", KEY),
        ("http://to wer", KEY),
        ("tower:port", KEY),
        ("{lidarr}", ""),
        ("{lidarr}", "two words"),
    ],
)
def test_what_cannot_be_right_is_not_tried(browser, lidarr, address, key):
    page = connect_lidarr(browser, lidarr, address.format(lidarr=lidarr.url), key)

    assert page.status == 422
    assert page.one(".problem")
    assert lidarr.requests == []


def test_a_saved_key_is_never_sent_to_another_address(browser, lidarr, other_lidarr):
    page = connect_lidarr(browser, lidarr)
    assert "Connected" in lidarr_part(
        browser.submit(page, "Test and save Lidarr")
    )  # The same address.

    page = browser.submit(
        browser.open(CONNECTIONS), "Test and save Lidarr", address=other_lidarr.url
    )

    assert "enter the key" in page.one(".problem").get_text()
    assert other_lidarr.requests == []
    assert browser.open(CONNECTIONS).one("[name=address]")["value"] == lidarr.address

    connect_lidarr(browser, other_lidarr)
    assert browser.open(CONNECTIONS).one("[name=address]")["value"] == other_lidarr.address


def test_testing_the_address_in_use_discards_the_new_one_even_if_it_fails(browser, lidarr):
    connect_lidarr(browser, lidarr)
    page = connect_lidarr(browser, lidarr, "127.0.0.1:1")
    assert "Discard the new connection" in page.text
    lidarr.outage = "down"

    page = browser.submit(page, "Test and save Lidarr", address=lidarr.address)

    assert "can't reach" in page.one(".problem").get_text()
    assert "Discard the new connection" not in page.text


def test_the_key_is_never_shown_or_logged(browser, tourtape, lidarr):
    lidarr.errors["GET /system"] = Response.json({"message": f"Bad {KEY}{' ' * 253}{KEY}"}, 500)
    connect_lidarr(browser, lidarr)
    lidarr.errors.clear()
    connect_lidarr(browser, lidarr)
    connect_lidarr(browser, lidarr, key="mistyped-lidarr-key")

    logs = browser.open("/logs")

    seen = tourtape.log + "".join(page.response.text for page in browser.pages)
    assert "Bad [hidden]" in logs.text
    assert KEY[:9] not in seen  # Not a part of it either, where the entry was cut off.
    assert "mistyped-lidarr-key" not in seen


def test_nothing_is_saved_if_the_session_ended_during_the_test(
    browser, other_browser, tourtape, lidarr
):
    tourtape.timeout_seconds = 30
    tourtape.restart()
    choose_method(browser, "either", "a sample password")
    sign_in_with_password(other_browser, "a sample password")
    lidarr.gate.clear()
    slow = Thread(target=connect_lidarr, args=[other_browser, lidarr], daemon=True)
    slow.start()
    deadline = time.monotonic() + 8
    while not lidarr.requests:
        assert time.monotonic() < deadline
        time.sleep(0.01)

    choose_method(browser, "either", "another password")  # It ends the other sessions.
    lidarr.gate.set()
    slow.join(8)

    assert other_browser.pages[-1].path == "/sign-in"
    assert "Connected" not in lidarr_part(browser.open(CONNECTIONS))


def test_a_certificate_that_is_not_trusted_is_named_as_the_reason(browser, tmp_path):
    key, certificate = tmp_path / "key.pem", tmp_path / "certificate.pem"
    subprocess.run(
        [
            *("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2"),
            *("-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost"),
            *("-keyout", key, "-out", certificate),
        ],
        check=True,
        capture_output=True,
    )
    server = HTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    context.load_cert_chain(certificate, key)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
    try:
        page = connect_lidarr(browser, None, f"https://localhost:{server.server_address[1]}")
    finally:
        server.shutdown()
        server.server_close()

    assert "certificate" in page.one(".problem").get_text()
