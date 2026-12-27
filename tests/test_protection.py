import pytest

from tests.steps import SETUP


@pytest.mark.parametrize(
    "headers", [{}, {"Origin": "null"}, {"Origin": "http://elsewhere.example"}]
)
def test_a_change_asked_for_by_another_site_is_refused(browser, tourtape, plex_tv, headers):
    response = browser.http.post(f"{tourtape.url}{SETUP}/sign-in", headers=headers)

    assert response.status_code == 403
    assert plex_tv.requests == []
