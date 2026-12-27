"""Signing in to Tourtape and out of it, and choosing how."""

from starlette.datastructures import FormData
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from tourtape import cookies
from tourtape.access import SHORTEST_PASSWORD, Method, Refused, TooManyAttempts
from tourtape.media_server import MediaServerError, SignInExpired
from tourtape.media_server_sign_in import MediaServerSignIn, Started
from tourtape.pages import SidebarEntry, keep_session, render, services, takes_form
from tourtape.security import SESSION_COOKIE, SETUP, SIGN_IN

MEDIA_SERVER = f"{SIGN_IN}/media-server"
METHOD = "/settings/sign-in"

sidebar = SidebarEntry("Sign-in", METHOD, icon="sign_in", position=50)
media_server_sign_in = MediaServerSignIn(MEDIA_SERVER)


# With a password, or the code that a reset printed


def show(request: Request) -> Response:
    if request.state.session:
        return _go_on(request)
    return _sign_in_page(request)


@takes_form
def sign_in(request: Request, form: FormData) -> Response:
    access = services(request).access
    try:
        if "code" in form:
            key = access.with_code(str(form["code"]))
        else:
            address = request.client.host if request.client else ""
            key = access.with_password(str(form.get("password", "")), address)
    except Refused as error:
        status = 429 if isinstance(error, TooManyAttempts) else 422
        return _sign_in_page(request, str(error), status)
    response = _go_on(request)
    keep_session(response, key, https=cookies.came_over_https(request))
    return response


def sign_out(request: Request) -> Response:
    services(request).access.sign_out(request.state.session)
    response = RedirectResponse(SIGN_IN, 303)
    cookies.remove(response, SESSION_COOKIE)
    return response


def _go_on(request: Request) -> Response:
    chosen = services(request).access.ways_in().method
    return RedirectResponse("/" if chosen else METHOD, 303)


def _sign_in_page(
    request: Request,
    problem: str | None = None,
    status: int = 200,
    started: Started | None = None,
) -> Response:
    access = services(request).access
    if access.setup_is_open():
        return RedirectResponse("/", 303)  # Nobody can sign in yet.
    return render(
        request,
        "sign_in.html",
        status,
        problem=problem,
        ways=access.ways_in(),
        sign_in_url=started and started.url,
    )


# With the media server account. Someone who is signed in uses this to show that it works.


def start_media_server(request: Request) -> Response:
    if not request.state.session and not services(request).access.ways_in().media_server:
        return RedirectResponse(SIGN_IN, 303)
    try:
        return media_server_sign_in.start(request)
    except TooManyAttempts as error:
        return _media_server_problem(request, str(error), 429)
    except MediaServerError as error:
        return _media_server_problem(request, str(error), 502)


def finish_media_server(request: Request) -> Response:
    """The media server sends the user back here."""
    started = media_server_sign_in.started(request)
    if not started:
        return RedirectResponse(METHOD if request.state.session else SIGN_IN, 303)
    try:
        done = _finish(request, started, RedirectResponse(_next(request), 303))
    except SignInExpired as error:
        return _media_server_problem(request, str(error))
    except Refused as error:
        return _media_server_problem(request, str(error), 403)
    except MediaServerError as error:
        return _media_server_problem(request, str(error), started=started)
    return done or _media_server_problem(request, None, started=started)


def check_media_server(request: Request) -> Response:
    """Asked by the waiting page: has the user signed in yet?"""
    if started := media_server_sign_in.started(request):
        try:
            done = Response(headers={"HX-Redirect": _next(request)})
            return _finish(request, started, done) or Response(status_code=204)
        except SignInExpired, Refused:
            pass
        except MediaServerError:
            return Response(status_code=204)
    return Response(headers={"HX-Redirect": MEDIA_SERVER})  # It says what went wrong.


def _finish(request: Request, started: Started, response: Response) -> Response | None:
    """The response, once the user has signed in. Their token is not kept."""
    account = media_server_sign_in.account(request, started)
    if not account:
        return None
    with services(request).database.write() as conn:
        if not media_server_sign_in.use_up(conn, started):
            return response
        key = services(request).access.with_account(conn, request.state.session, account.id)
    if key:
        keep_session(response, key, https=started.https)
    return response


def _next(request: Request) -> str:
    chosen = services(request).access.ways_in().method
    return METHOD if request.state.session or not chosen else "/"


def _media_server_problem(
    request: Request, problem: str | None, status: int = 200, started: Started | None = None
) -> Response:
    if request.state.session:
        return _method_page(request, problem, status, started=started)
    return _sign_in_page(request, problem, status, started)


# Choosing how to sign in


def show_method(request: Request) -> Response:
    return _method_page(request, saved="saved" in request.query_params)


@takes_form
def choose_method(request: Request, form: FormData) -> Response:
    access = services(request).access
    first_time = access.ways_in().method is None
    try:
        method = Method(form.get("method", ""))
    except ValueError:
        return _method_page(request, "Choose a way to sign in first.", 422)
    passwords = [str(form.get(name, "")) for name in ("password", "again")]
    try:
        key = access.choose(request.state.session, method, *passwords)
    except Refused as error:
        return _method_page(request, str(error), 422, wanted=method)
    response = RedirectResponse("/" if first_time else f"{METHOD}?saved", 303)
    keep_session(response, key, https=cookies.came_over_https(request))
    return response


def _method_page(
    request: Request,
    problem: str | None = None,
    status: int = 200,
    *,
    wanted: Method | None = None,
    started: Started | None = None,
    saved: bool = False,
) -> Response:
    access = services(request).access
    if access.setup_is_open():
        return RedirectResponse(SETUP, 303)
    current = access.ways_in().method
    untested = {
        method for method in Method if access.needs_media_server_test(request.state.session, method)
    }
    return render(
        request,
        "sign_in_method.html",
        status,
        problem=problem,
        saved=saved,
        first_time=current is None,
        wanted=wanted or current or (Method.PASSWORD if untested else Method.MEDIA_SERVER),
        untested=untested,
        shortest_password=SHORTEST_PASSWORD,
        sign_in_url=started and started.url,
    )


routes = [
    Route(SIGN_IN, show),
    Route(SIGN_IN, sign_in, methods=["POST"]),
    Route("/sign-out", sign_out, methods=["POST"]),
    Route(MEDIA_SERVER, finish_media_server),
    Route(MEDIA_SERVER, start_media_server, methods=["POST"]),
    Route(f"{MEDIA_SERVER}/check", check_media_server),
    Route(METHOD, show_method),
    Route(METHOD, choose_method, methods=["POST"]),
]
