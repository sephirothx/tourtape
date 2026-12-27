"""The theme, and saving what the user chose about how pages look."""

from starlette.datastructures import FormData
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from tourtape import look
from tourtape.pages import SidebarEntry, render, services, takes_form

LOOK = "/settings/look"

sidebar = SidebarEntry("Theme", LOOK, icon="theme", position=55)


def show(request: Request) -> Response:
    return render(request, "theme.html")


@takes_form
def choose(request: Request, form: FormData) -> Response:
    with services(request).database.write() as conn:
        look.choose(conn, form)
    back = str(form.get("back", ""))
    # Only to a page of Tourtape. Browsers read "//" and "/\" as the start of another site.
    if not back.startswith("/") or back[1:2] in ("/", "\\"):
        back = "/"
    return RedirectResponse(back, 303)


routes = [
    Route(LOOK, show),
    Route(LOOK, choose, methods=["POST"]),
]
