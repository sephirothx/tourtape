import socket
import time

from tests.steps import (
    SETLISTFM_SETUP,
    SETUP,
    artist_names,
    artists_page,
    connect_plex,
    sign_in_to_plex,
    start_sign_in,
)


def test_signing_in_and_choosing_a_server_and_library_leads_to_the_library_artists(
    browser, plex_tv, plex
):
    plex.add_artist("Sample Band")

    servers = sign_in_to_plex(browser, plex_tv)
    assert "Sample User" in servers.text
    libraries = browser.submit(servers, "Connect", server="sample-machine-1")
    assert "Films" not in libraries.text  # Not a music library.
    page = browser.submit(libraries, "Use this library", library="1")

    assert page.path == SETLISTFM_SETUP  # The next step.
    assert artist_names(artists_page(browser)) == ["Sample Band"]


def test_the_page_waits_until_the_user_has_signed_in(browser, plex_tv, plex):
    code = start_sign_in(browser)["code"]
    assert "Waiting for you to sign in" in browser.open(SETUP).text
    assert browser.open(f"{SETUP}/sign-in").status == 204

    plex_tv.approve(code)

    done = browser.open(f"{SETUP}/sign-in")
    assert done.response.headers["HX-Redirect"] == f"{SETUP}/server"
    assert browser.open(f"{SETUP}/server").form("Connect")


def test_another_browser_cannot_take_over_a_sign_in(browser, other_browser, plex_tv, plex):
    opened_with = start_sign_in(browser)
    plex_tv.approve(opened_with["code"])

    assert other_browser.open(opened_with["forwardUrl"]).path == SETUP
    assert browser.open(opened_with["forwardUrl"]).path == f"{SETUP}/server"


def test_a_sign_in_that_plex_has_forgotten_can_be_started_again(browser, plex_tv, plex):
    start_sign_in(browser)
    plex_tv.expire_pins()

    page = browser.open(SETUP)

    assert "took too long" in page.text
    assert "Waiting" not in page.text
    assert sign_in_to_plex(browser, plex_tv).path == f"{SETUP}/server"


def test_a_sign_in_is_given_up_after_half_an_hour(browser, plex_tv, plex, clock):
    start_sign_in(browser)
    clock.advance(minutes=31)

    assert "Waiting" not in browser.open(SETUP).text


def test_setup_says_so_when_plex_tv_is_down(browser, plex_tv, plex):
    plex_tv.outage = "down"

    page = browser.submit(browser.open(SETUP), "Sign in to Plex")

    assert "Tourtape can't reach plex.tv" in page.text
    assert page.form("Sign in to Plex")


def test_the_token_goes_only_to_an_address_where_the_chosen_server_answers(
    browser, plex_tv, plex, add_plex_server
):
    impostor = add_plex_server("Someone else's", "another-machine")
    nobody = "http://127.0.0.1:1"
    plex_tv.offer(plex, [impostor.url, nobody, plex.url])
    plex.add_artist("Sample Band")

    servers = sign_in_to_plex(browser, plex_tv)
    libraries = browser.submit(servers, "Connect", server="sample-machine-1")

    assert plex.url in libraries.text
    browser.submit(libraries, "Use this library", library="1")
    assert artist_names(artists_page(browser)) == ["Sample Band"]
    assert {r.path for r in impostor.requests} == {"/identity"}
    assert impostor.tokens_received == []


def test_a_server_swapped_during_setup_gets_no_token(browser, plex_tv, plex):
    servers = sign_in_to_plex(browser, plex_tv)
    libraries = browser.submit(servers, "Connect", server="sample-machine-1")
    received = len(plex.tokens_received)
    plex.machine_id = "another-machine"

    page = browser.submit(libraries, "Use this library", library="1")

    assert "isn't the Plex server Sample Server" in page.text
    assert len(plex.tokens_received) == received


def test_the_plain_address_is_used_when_the_name_that_plex_made_is_blocked(browser, plex_tv, plex):
    plex_tv.offer(plex, names_blocked=True)

    page = browser.submit(sign_in_to_plex(browser, plex_tv), "Connect", server="sample-machine-1")

    assert page.path == f"{SETUP}/library"
    assert plex.url in page.text


def test_the_plain_address_is_not_used_when_the_server_requires_https(browser, plex_tv, plex):
    plex_tv.offer(plex, names_blocked=True, https_required=True)

    page = browser.submit(sign_in_to_plex(browser, plex_tv), "Connect", server="sample-machine-1")

    assert "can't reach the Plex server Sample Server" in page.text
    assert plex.requests == []


def test_an_address_that_never_answers_is_not_waited_for(browser, plex_tv, plex):
    """Such as that of another Docker network, which Plex lists as being at home."""
    with socket.create_server(("127.0.0.1", 0)) as silent:
        dead = f"http://127.0.0.1:{silent.getsockname()[1]}"
        plex_tv.offer(plex, [dead, plex.url])
        servers = sign_in_to_plex(browser, plex_tv)
        started = time.monotonic()

        page = browser.submit(servers, "Connect", server="sample-machine-1")

        assert time.monotonic() - started < 4  # Its own time would be 5 seconds.
    assert plex.url in page.text


def test_a_better_address_that_is_a_little_slower_is_preferred(
    browser, plex_tv, plex, add_plex_server
):
    slow = add_plex_server("Sample Server", plex.machine_id)
    answer = slow.handle

    def handle(asked):
        time.sleep(0.3)
        return answer(asked)

    slow.handle = handle
    plex_tv.offer(plex, [slow.url, plex.url])

    page = browser.submit(sign_in_to_plex(browser, plex_tv), "Connect", server="sample-machine-1")

    assert slow.url in page.text


def test_an_address_that_plex_describes_only_partly_is_passed_over(browser, plex_tv, plex):
    plex_tv.servers[0]["connections"].insert(0, {"local": True})

    page = browser.submit(sign_in_to_plex(browser, plex_tv), "Connect", server="sample-machine-1")

    assert page.path == f"{SETUP}/library"


def test_an_answer_of_plex_that_makes_no_sense_is_explained(browser, plex_tv, plex):
    servers = sign_in_to_plex(browser, plex_tv)
    plex_tv.servers[0]["connections"] = "nonsense"

    page = browser.submit(servers, "Connect", server="sample-machine-1")

    assert "Tourtape doesn't understand the answer of Plex" in page.text


def test_a_server_that_answers_nowhere_can_be_given_an_address(browser, plex_tv, plex):
    plex_tv.offer(plex, ["http://127.0.0.1:1"])

    page = browser.submit(sign_in_to_plex(browser, plex_tv), "Connect", server="sample-machine-1")
    assert "can't reach the Plex server Sample Server" in page.text

    page = browser.submit(page, "Connect", address=f"localhost:{plex.port}")
    assert page.path == f"{SETUP}/library"
    assert f"localhost:{plex.port}" in page.text


def test_a_typed_address_is_refused_if_another_server_answers_there(
    browser, plex_tv, plex, add_plex_server
):
    impostor = add_plex_server("Someone else's", "another-machine")

    page = browser.submit(
        sign_in_to_plex(browser, plex_tv),
        "Connect",
        server="sample-machine-1",
        address=impostor.url,
    )

    assert "isn't the Plex server Sample Server" in page.text
    assert page.one("[name=address]")["value"] == impostor.url
    assert impostor.tokens_received == []


def test_a_typed_address_that_makes_no_sense_is_explained(browser, plex_tv, plex):
    servers = sign_in_to_plex(browser, plex_tv)

    for address in ("ftp://tower", "tower/plex", "user:secret@tower", "tower:port", "my tower"):
        page = browser.submit(servers, "Connect", server="sample-machine-1", address=address)
        assert "doesn't look like an address" in page.text


def test_the_token_is_not_sent_when_another_server_takes_over_the_address(
    browser, plex_tv, plex, clock
):
    plex.add_artist("Sample Band")
    connect_plex(browser, plex_tv, address=plex.url)
    received = len(plex.tokens_received)
    plex.machine_id = "another-machine"
    clock.advance(minutes=10)

    page = artists_page(browser)

    assert "isn't the Plex server Sample Server" in page.text
    assert artist_names(page) == ["Sample Band"]
    assert len(plex.tokens_received) == received


def test_the_token_does_not_follow_a_redirect(browser, plex_tv, plex, add_plex_server, clock):
    connect_plex(browser, plex_tv)
    elsewhere = add_plex_server("Someone else's", "another-machine")
    plex.redirects_to = elsewhere.url
    clock.advance(minutes=10)

    assert artists_page(browser).one(".problem")
    assert elsewhere.requests == []


def test_a_server_that_moved_is_found_again(browser, plex_tv, plex, add_plex_server, clock):
    connect_plex(browser, plex_tv)
    moved = add_plex_server("Sample Server", "sample-machine-1")
    moved.add_artist("Sample Band")
    plex_tv.offer(moved)
    plex.outage = "down"
    clock.advance(minutes=10)

    assert artist_names(artists_page(browser)) == ["Sample Band"]


def test_a_fallback_address_is_left_once_the_better_one_works_again(
    browser, plex_tv, plex, add_plex_server, clock
):
    second_way = add_plex_server("Sample Server", "sample-machine-1")  # To the same server.
    plex_tv.offer(plex, [plex.url, second_way.url])
    for way in (plex, second_way):
        way.add_artist("Sample Band")
    connect_plex(browser, plex_tv)
    assert second_way.tokens_received == []

    plex.outage = "down"
    clock.advance(minutes=6)
    assert artists_page(browser).all(".problem") == []
    received = len(second_way.tokens_received)
    assert received > 0

    plex.outage = None
    plex.add_artist("Second Band")
    clock.advance(minutes=6)
    assert artist_names(artists_page(browser)) == ["Sample Band", "Second Band"]
    assert len(second_way.tokens_received) == received


def test_the_library_is_read_while_plex_tv_is_down(browser, plex_tv, plex, clock):
    connect_plex(browser, plex_tv)
    plex_tv.outage = "down"
    plex.add_artist("Sample Band")
    clock.advance(minutes=6)

    assert artist_names(artists_page(browser)) == ["Sample Band"]


def test_the_choices_survive_a_restart(browser, tourtape, plex_tv, plex, clock):
    plex.add_artist("Sample Band")
    connect_plex(browser, plex_tv)

    tourtape.restart()
    assert artist_names(browser.open("/artists")) == ["Sample Band"]

    plex.add_artist("Second Band")
    clock.advance(minutes=10)
    assert artist_names(artists_page(browser)) == ["Sample Band", "Second Band"]


def test_an_unfinished_change_leaves_the_connection_in_use(browser, plex_tv, plex, clock):
    connect_plex(browser, plex_tv)
    sign_in_to_plex(browser, plex_tv)
    plex.add_artist("Sample Band")
    clock.advance(minutes=10)

    assert artist_names(artists_page(browser)) == ["Sample Band"]


def test_choosing_another_library_replaces_the_artists(browser, plex_tv, plex):
    plex.add_library("3", "Live recordings")
    plex.add_artist("Sample Band")
    plex.add_artist("Stage Band", library="3")
    connect_plex(browser, plex_tv)

    assert artist_names(connect_plex(browser, plex_tv, library="3")) == ["Stage Band"]


def test_tokens_are_never_shown_or_logged(browser, tourtape, plex_tv, plex, clock):
    plex.add_artist("Sample Band")
    page = connect_plex(browser, plex_tv)
    browser.open(page.one(".card img")["src"])
    for path in (SETUP, f"{SETUP}/server", f"{SETUP}/library"):
        browser.open(path)
    plex.token = "a-new-token"  # So that the saved one is refused.
    clock.advance(minutes=10)
    assert artists_page(browser).one(".problem")
    assert "Could not read the library" in tourtape.log  # The log does say what went wrong.

    seen = [p.response.text + str(p.response.headers) for p in browser.pages]
    for text in (*seen, tourtape.log):
        assert "made-up-account-token" not in text
        assert "made-up-server-token" not in text
    for request in plex.requests + plex_tv.requests:
        assert "token" not in str(request.query).lower()
