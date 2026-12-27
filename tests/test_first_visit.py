from tests.steps import connect_plex


def test_a_first_visit_leads_to_the_plex_sign_in(browser):
    page = browser.open("/")

    assert page.status == 200
    assert "Connect your media server" in page.title
    assert page.form("Sign in to Plex")


def test_the_sidebar_offers_only_pages_that_exist(browser, plex_tv, plex):
    page = connect_plex(browser, plex_tv)

    links = page.all("nav a")
    assert [link.get_text(strip=True) for link in links] == [
        "Artists",
        "Tours",
        "Missing",
        "Activity",
        "Sign-in",
        "Lidarr",
        "Theme",
        "Logs",
    ]
    assert [browser.open(link["href"]).path for link in links] == [
        "/artists",
        "/tours",
        "/missing",
        "/activity",
        "/settings/sign-in",
        "/settings/lidarr",
        "/settings/look",
        "/logs",
    ]
