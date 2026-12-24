"""The web interface's routes, mounted on the server app."""

from __future__ import annotations

from pathlib import Path

from starlette.requests import Request
from starlette.responses import HTMLResponse, Response
from starlette.routing import BaseRoute, Mount, Route
from starlette.staticfiles import StaticFiles

from agentos.web.render import EMPTY, Fragment, render


def page(body: Fragment, status: int = 200) -> HTMLResponse:
    """A page for the browser; it is never kept by the browser or a proxy."""
    return HTMLResponse(body, status, {"Cache-Control": "no-store"})


def _home(_: Request) -> Response:
    return page(render("frame", title="AgentOS", page="home", main=EMPTY))


def web_routes() -> list[BaseRoute]:
    """The page frame at `/` and the script and style sheet under `/static`."""
    static = Path(__file__).parent / "static"
    return [Route("/", _home), Mount("/static", StaticFiles(directory=static))]
