"""The web interface's routes, mounted on the server app."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from starlette.responses import HTMLResponse, Response
from starlette.routing import BaseRoute, Mount, Route
from starlette.staticfiles import StaticFiles

from agentos.web.render import Fragment

if TYPE_CHECKING:
    from agentos.web.session import Sessions


def page(body: Fragment, status: int = 200) -> HTMLResponse:
    """A page for the browser; it is never kept by the browser or a proxy."""
    return HTMLResponse(body, status, {"Cache-Control": "no-store"})


def redirect(path: str) -> Response:
    """Send the browser to another page after a POST."""
    return Response(status_code=303, headers={"Location": path, "Cache-Control": "no-store"})


def notice_tone(status: int) -> str:
    """The extra class of a notice: refused and failed results look different from good news."""
    return " danger" if status >= 400 else ""


def web_routes(sessions: Sessions, pages: list[Route]) -> list[BaseRoute]:
    """The pages, the session routes and the script and style sheet under `/static`."""
    static = Path(__file__).parent / "static"
    return [*sessions.routes(), *pages, Mount("/static", StaticFiles(directory=static))]
