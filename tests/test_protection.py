import pytest

from tests.steps import SETUP, connect_plex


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
